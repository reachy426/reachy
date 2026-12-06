"""brain/motion_loop.py — 50Hz 动作主循环：三层混合 + 手势反应 + 情绪推演。

从 brain/runtime.py 拆出以守住 200 行上限。THINKING/SPEAKING 期间冻结打盹计时；
打盹或摆手等手势经 FSM 反应；最终目标仍由 mixer → HeadLimiter 硬限幅。
"""

from __future__ import annotations

import asyncio
import time

from brain.proactive import Greeter
from config import config
from motion.groove import Groove


async def _speak_canned(fsm, text: str) -> None:
    """主动问候的固定短句：直接走 TTS 播放，不经过 LLM。"""
    tts, duplex = getattr(fsm, "_tts", None), getattr(fsm, "_duplex", None)
    if tts is None or duplex is None:
        return
    try:
        async for chunk in tts.stream(text):
            await duplex.write(chunk)
        duplex.drain()
    except Exception as exc:  # noqa: BLE001 — 问候失败只记录，不影响主循环
        print(f"[PROACTIVE] 语音问候失败({type(exc).__name__})，仅做动作", flush=True)


async def run_motion(fsm, stop_event: asyncio.Event, vision=None) -> None:
    from brain.runtime import State  # 延迟导入避免与 runtime 循环依赖

    groove = Groove(config.music_groove_enabled)
    greeter = Greeter(config.proactive_greet_enabled, config.proactive_away_sec,
                      config.proactive_cooldown_sec)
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
        idle = fsm.state in (State.IDLE, State.LISTENING)
        groove.update(getattr(fsm, "mic_rms", 0.0), now,
                      voice=now < getattr(fsm, "_voice_until", 0.0), allowed=idle)
        face = vision.latest() if vision is not None else None
        greeting = greeter.update(now, face is not None, idle)
        if greeting:
            print("[PROACTIVE] 触发欢迎", flush=True)
            fsm.affect.on_speech(now); fsm.overlay.trigger("perk", now)
            if config.proactive_speak:
                asyncio.create_task(_speak_canned(fsm, greeting))
        if fsm.state is State.DANCING:
            head, antennas, body = fsm._dance.pose_at(t)
            fsm.mini.set_target(head=fsm.head_limit.apply(head, dt),
                                antennas=antennas, body_yaw=body)
        else:
            gain = config.idle_gain if fsm.state is State.IDLE else config.dialogue_gain
            head, antennas, body = fsm.mixer.compose(
                now, dt, t, speaking=fsm.state is State.SPEAKING, rms=fsm.current_rms,
                face=face, gaze_gain=gain, groove=groove.pose_at(t) if idle else None)
            fsm.mini.set_target(head=head, antennas=antennas, body_yaw=body)
        await asyncio.sleep(fsm.mixer.period)
