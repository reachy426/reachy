"""motion/beat_pll.py — 轻量锁相拍点预测器（Kick/Snare 驱动，无训练、纯因果）。

输入 ADTOF 已扣延迟的真实起音时刻；输出「下一拍时刻 / 拍号奇偶 / 锁定状态 / BPM」。
只接受落在当前拍格 ±25% 窗内的 Kick/Snare → 16 分切分与加花自动忽略；
2 s 无鼓平滑释放回待机。头部动作据此提前 MOTION_LEAD_MS 发出，压掉机械滞后。
"""
from __future__ import annotations

import os

MIN_BPM, MAX_BPM = 60.0, 180.0
TOL = 0.25            # 拍格接受窗（±25% 拍长）
K_PHASE = 0.30        # 相位修正增益
K_PERIOD = 0.30       # 周期修正增益（按相邻接受拍的间隔估计，不受相位位移干扰）
LOCK_CONF = 0.50      # 判定锁定的置信度（稳拍 3 拍 / 有先验 2 拍）
RELEASE_S = 2.0       # 无鼓静音 → 释放
DEFAULT_LEAD_MS = 130.0
LEAD_RANGE = (0.0, 300.0)

_lead_ms = float(os.getenv("MOTION_LEAD_MS", "") or DEFAULT_LEAD_MS)
_lead_ms = min(LEAD_RANGE[1], max(LEAD_RANGE[0], _lead_ms))


def lead_ms() -> float:
    """头部提前量（ms）：env 初值 + 调试台滑块实时覆盖。"""
    return _lead_ms


def set_lead_ms(value: float) -> float:
    global _lead_ms
    _lead_ms = min(LEAD_RANGE[1], max(LEAD_RANGE[0], float(value)))
    return _lead_ms


def _clamp_period(period: float) -> float:
    return min(60.0 / MIN_BPM, max(60.0 / MAX_BPM, period))


class BeatPLL:
    """单拍轨锁相环：t_next 为预测的下一拍时刻，parity 记录每一奇偶拍的主鼓件。"""

    def __init__(self, bpm: float = 0.0, *, tol: float = TOL) -> None:
        self.tol = tol
        self.conf = 0.0
        self.period = _clamp_period(60.0 / bpm) if bpm > 0 else 0.0
        self._t_next = 0.0
        self._last_hit = -1e9
        self._last_t = 0.0                 # 上一个被接受的拍时刻（算周期用）
        self._last_update = 0.0
        self._slot = 0                     # 下一拍的奇偶位（0/1）
        self._kind = {0: "kick", 1: "snare"}   # 奇偶拍主件（可被实测投票改写）

    # --- 输入 -----------------------------------------------------------
    def note(self, kind: str, t: float) -> bool:
        """喂一个真实起音（秒）。接受并修正相位/周期时返回 True。"""
        if kind not in ("kick", "snare"):
            return False
        if self._last_hit <= -1e8:                   # 尚未锚定（冷启动/切歌后首击）
            self.period = self.period or 0.5         # 有元数据先验则沿用其周期
            self._t_next = t
            self._slot = 0 if kind == "kick" else 1
            self._kind[self._slot] = kind
            self.conf = max(self.conf, 0.22)
            self._last_hit = self._last_t = t
            return True
        idx = round((t - self._t_next) / self.period)      # 最近拍格
        err = t - (self._t_next + idx * self.period)
        if abs(err) >= self.tol * self.period:             # 切分/加花/双击 → 丢弃
            return False
        self._last_hit = t
        elapsed = t - self._last_t                          # 相邻接受拍的实测间隔
        n = max(1, round(elapsed / self.period))
        if (elapsed > 0.5 * self.period
                and abs(elapsed - n * self.period) < self.tol * self.period * n):
            observed = elapsed / n
            self.period = _clamp_period(self.period + K_PERIOD * (observed - self.period))
            self._last_t = t
        self._t_next += K_PHASE * err                       # 相位对齐到实测拍点
        self.conf = min(1.0, self.conf + 0.18)
        self._kind[(self._slot + idx) % 2] = kind           # 奇偶拍主件投票
        return True

    def set_prior(self, bpm: float | None) -> None:
        """元数据 BPM 冷启动先验（60–180 折叠）：还没锁住时才采纳。"""
        if not bpm or bpm <= 0.0 or self.conf >= LOCK_CONF:
            return
        period = 60.0 / float(bpm)
        while period < 60.0 / MAX_BPM:      # 半频折叠：太快 → 取一半
            period *= 2.0
        while period > 60.0 / MIN_BPM:      # 倍频折叠：太慢 → 取一半周期
            period /= 2.0
        if self.period <= 0.0:
            self.period = _clamp_period(period)
            self.conf = max(self.conf, 0.35)   # 元数据可信：先验直接给基础置信度

    # --- 时钟 -----------------------------------------------------------
    def update(self, now: float) -> None:
        """推进到 now：滚过已过去的拍；静音 2 s 平滑释放（时间常数与调用频率无关）。"""
        if self.period > 0.0:
            while self._t_next <= now:
                self._t_next += self.period
                self._slot = 1 - self._slot
        dt = max(0.0, now - self._last_update)
        self._last_update = now
        if self._last_hit <= -1e8:                           # 未锚定：不衰减
            return
        if now - self._last_hit > RELEASE_S:
            silence = now - self._last_hit - RELEASE_S
            self.conf = max(0.0, self.conf - 0.35 * silence - 0.05 * dt)
        else:
            self.conf = max(0.0, self.conf - 0.05 * dt)      # 拍间轻衰减 ≈0.025/拍

    def reset(self) -> None:
        """切歌/暂停：保留周期先验，置信度归零重新锁。"""
        self.conf = 0.0
        self._t_next = 0.0
        self._last_hit = -1e9
        self._last_t = 0.0
        self._last_t = 0.0                 # 上一个被接受的拍时刻（算周期用）
        self._slot = 0

    # --- 输出 -----------------------------------------------------------
    @property
    def locked(self) -> bool:
        return self.conf >= LOCK_CONF and self.period > 0.0

    @property
    def bpm(self) -> float:
        return 60.0 / self.period if self.period > 0.0 else 0.0

    @property
    def next_beat_time(self) -> float:
        return self._t_next

    @property
    def beat_kind(self) -> str:
        """下一拍属于 kick 拍还是 snare 拍（1/3 拍 vs 2/4 拍）。"""
        return self._kind.get(self._slot, "kick")


__all__ = [
    "DEFAULT_LEAD_MS",
    "LEAD_RANGE",
    "LOCK_CONF",
    "BeatPLL",
    "lead_ms",
    "set_lead_ms",
]
