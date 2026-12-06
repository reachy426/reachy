"""四条无说明录音：深睡、唤醒、思考等待、无人敲门。"""
from __future__ import annotations

KNOCK_AFTER = 120.0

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
    if face is not None or fsm.affect.idle < 30:
        fsm._knocked = False


def note_waiting(fsm, *, music_on: bool) -> None:
    moves = getattr(fsm, "moves", None)
    if moves is not None and not music_on:
        moves.request("emotions", "waiting")
