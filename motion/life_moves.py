"""生活动作：深睡/唤醒/无人敲门，外加闲时随机小动作（情绪库 + 短编舞）。"""
from __future__ import annotations

import random

from motion.mood_pool import pick_idle

KNOCK_AFTER = 120.0
IDLE_AFTER = 20.0        # 安静这么久之后才开始自娱，别刚聊完就扭
IDLE_MIN, IDLE_MAX = 40.0, 100.0
_rng = random.Random(5)


def _idle_move(fsm, now: float, *, face, idle: bool) -> bool:
    """闲着、有观众、没打盹时，按情绪基线随机挑一条库动作。"""
    affect = fsm.affect
    if not idle or face is None or affect.dozing or affect.idle < IDLE_AFTER:
        return False
    if now < getattr(fsm, "_next_idle_move", 0.0):
        return False
    kind, name = pick_idle(_rng, valence=affect.valence, arousal=affect.arousal,
                           last=getattr(fsm, "_last_idle_move", None))
    if not fsm.moves.request(kind, name):
        return False
    fsm._next_idle_move = now + _rng.uniform(IDLE_MIN, IDLE_MAX)
    fsm._last_idle_move = name
    print(f"[IDLE] 自娱 {kind}/{name}", flush=True)
    return True


def apply(fsm, now: float, *, face, idle: bool, music_on: bool) -> None:
    moves = getattr(fsm, "moves", None)
    if moves is None:
        return
    if music_on or fsm.state.name in ("SPEAKING", "DANCING"):
        moves.cancel()
        return
    edge = fsm.affect.take_edge()
    if edge == "sleep" and idle:
        moves.request("emotions", "mini-deep-sleep", replace=True)
    elif edge == "wake" and idle:
        moves.request("emotions", "wake-mini-up", replace=True)
    elif (idle and face is None and not fsm.affect.dozing
          and fsm.affect.idle >= KNOCK_AFTER and not getattr(fsm, "_knocked", False)):
        fsm._knocked = moves.request("emotions", "toc-toc-toc") or fsm._knocked
    else:
        _idle_move(fsm, now, face=face, idle=idle)
    if face is not None or fsm.affect.idle < 30:
        fsm._knocked = False
