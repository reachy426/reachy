"""brain/motion_loop.py — 50Hz 动作主循环：三层混合 + 手势反应 + 情绪推演。

从 brain/runtime.py 拆出以守住 200 行上限。THINKING/SPEAKING 期间冻结打盹计时；
打盹或摆手等手势经 FSM 反应；最终目标仍由 mixer → HeadLimiter 硬限幅。
"""

from __future__ import annotations

import asyncio
import time

from config import config


async def run_motion(fsm, stop_event: asyncio.Event, vision=None) -> None:
    from brain.runtime import State  # 延迟导入避免与 runtime 循环依赖

    t0 = last = time.monotonic()
    while not stop_event.is_set():
        now = time.monotonic()
        dt, last = min(now - last, 0.1), now
        t = now - t0
        busy = fsm.state in (State.THINKING, State.SPEAKING)
        fsm.affect.update(now, active=busy)  # 忙态冻结空闲计时：长搜索/长回复不打盹
        eyes = getattr(vision, "_eyes", None) if vision is not None else None
        if eyes is not None:
            fsm.react_gesture(eyes.poll(now), now)
        if fsm.state is State.DANCING:
            head, antennas, body = fsm._dance.pose_at(t)
            fsm.mini.set_target(head=fsm.head_limit.apply(head, dt),
                                antennas=antennas, body_yaw=body)
        else:
            gain = config.idle_gain if fsm.state is State.IDLE else config.dialogue_gain
            head, antennas, body = fsm.mixer.compose(
                now, dt, t, speaking=fsm.state is State.SPEAKING, rms=fsm.current_rms,
                face=vision.latest() if vision is not None else None, gaze_gain=gain)
            fsm.mini.set_target(head=head, antennas=antennas, body_yaw=body)
        await asyncio.sleep(fsm.mixer.period)
