"""Reachy Mini 连接管理：连接、上电软启动、安全归位退出。

goto_target 属于一次性软启动/归位指令（阻塞式），只在启停阶段调用，
绝不在 30Hz 主循环内调用；主循环动画一律走非阻塞 set_target。
"""

from __future__ import annotations

from collections.abc import Callable
from contextlib import suppress

from reachy_mini import ReachyMini
from reachy_mini.reachy_mini import (
    INIT_ANTENNAS_JOINT_POSITIONS,
    INIT_HEAD_POSE,
)

from config import config

SOFT_START_DURATION = 1.5  # 上电软启动平滑过渡时长（秒）
HOME_DURATION = 1.5        # 退出归位时长（秒）


def blend_from_home(head, antennas, body: float, elapsed: float):
    from math import cos, pi

    from reachy_mini.utils.interpolation import linear_pose_interpolation

    if elapsed >= SOFT_START_DURATION:
        return head, antennas, body
    mix = (1.0 - cos(pi * max(0.0, elapsed) / SOFT_START_DURATION)) / 2.0
    return (linear_pose_interpolation(INIT_HEAD_POSE, head, mix),
            [neutral + (angle - neutral) * mix
             for neutral, angle in zip(INIT_ANTENNAS_JOINT_POSITIONS, antennas, strict=True)], body * mix)


def disconnect_mini(mini: ReachyMini) -> None:
    try:
        if (media := getattr(mini, "media_manager", None)) is not None:
            media.close()
    finally:
        mini.client.disconnect()


class ReachyConnection:
    """封装 ReachyMini 的连接生命周期与安全上电/断电流程。"""

    def __init__(self, media_backend: str | None = None, host: str | None = None, port: int | None = None) -> None:
        self._media_backend = media_backend or config.reachy_media_backend
        self._host = host or config.reachy_host
        self._port = port or config.reachy_port
        self.mini: ReachyMini | None = None

    def connect(self, stop_requested: Callable[[], bool] = lambda: False) -> ReachyMini | None:
        """连接真机并完成上电软启动：先 enable_motors 再平滑过渡到初始位姿。

        顺序说明：enable_motors 会把目标锁定在当前位姿再翻转扭矩，因此必须先
        enable_motors、后 goto_target，才能平滑过渡到初始位姿（防猛甩）。
        """
        if stop_requested():
            return None
        mini = ReachyMini(media_backend=self._media_backend, host=self._host, port=self._port)
        try:
            if stop_requested():
                disconnect_mini(mini)
                return None
            mini.enable_motors()
            if not stop_requested():
                mini.goto_target(
                    INIT_HEAD_POSE,
                    antennas=INIT_ANTENNAS_JOINT_POSITIONS,
                    duration=SOFT_START_DURATION,
                )
        except BaseException:
            with suppress(Exception):
                disconnect_mini(mini)
            raise
        self.mini = mini
        return mini

    def safe_shutdown(self) -> None:
        """安全归位：先取消运动，再平滑回到中立位姿（绝不在运动中硬断电）。"""
        mini, self.mini = self.mini, None
        if mini is None:
            return
        media = getattr(mini, "media_manager", None)
        try:
            if media is not None and getattr(media, "audio", None) is None:
                mini._move_cancelled = True  # no_media：不调 stop_playing
            else:
                mini.cancel_move()
        except Exception:  # noqa: BLE001, S110 — 退出取消失败不阻断归位
            pass
        try:
            mini.goto_target(
                INIT_HEAD_POSE,
                antennas=INIT_ANTENNAS_JOINT_POSITIONS,
                duration=HOME_DURATION,
            )
        except Exception:  # noqa: BLE001, S110 — 归位失败不阻断断开
            pass
        finally:
            with suppress(Exception):
                disconnect_mini(mini)

    def __enter__(self) -> ReachyMini:
        mini = self.connect()
        assert mini is not None
        return mini

    def __exit__(self, exc_type, exc_value, traceback) -> None:
        self.safe_shutdown()
