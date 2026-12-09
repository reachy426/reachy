"""brain/turn.py — 单轮生成+播报（从 runtime 拆出以守住 200 行）。"""

from __future__ import annotations

import asyncio
import time

from brain.dialogue_log import append_turn
from brain.music import music
from brain.runtime import SPEAK_HANGOVER, State
from brain.speak import stream_speak
from brain.tts import TTSServiceError
from motion.player import catalog_tag


async def speak_fixed(fsm, text: str, tts, duplex, stop_event) -> bool:
    """Preview and proactive lines share the dialogue speaker, not another PCM writer."""
    turn = fsm.turn_id
    async with fsm.voice_output:
        if stop_event.is_set() or fsm.turn_id != turn or fsm.state is State.DANCING:
            return False
        interrupt = fsm._interrupt = asyncio.Event()

        async def reply(_):
            return text

        try:
            return await stream_speak(turn, text, None, tts, duplex, stop_event, lambda: turn == fsm.turn_id,
                               fsm._on_speech_start, fsm._set_rms, on_segment=fsm._note_spoken,
                               on_playback=fsm.dialogue_event if fsm.dialogue is not None else None,
                               interrupt=interrupt, lookup=reply, await_playback=True)
        finally:
            if fsm._speech_guard:
                fsm._guard_until = time.monotonic() + SPEAK_HANGOVER
                fsm._speech_guard = False
            if fsm.state is State.SPEAKING:
                fsm.transition(State.LISTENING)


async def generate_and_speak(fsm, turn, text, llm, tts, duplex, stop_event) -> None:
    if turn != fsm.turn_id:
        return
    fsm._interrupt = asyncio.Event()
    fsm._reply_parts = []
    consumed: list[str] = []
    fsm.transition(State.THINKING)
    fsm.dialogue_event("thinking")
    mode = fsm.think.begin(time.monotonic(), text)  # 0 微晃 / 1 歪头 / 2 缓低头
    if mode == 2:
        print("[THINK] 缓低头（本轮不问画面）", flush=True)

    def note_segment(segment: str) -> None:
        fsm._reply_parts.append(segment)
        fsm._note_spoken(segment)
        named = catalog_tag(segment)
        if named and not music.enabled:
            fsm.moves.request(*named)

    def thinking() -> None:
        if fsm.state is State.THINKING:
            now = time.monotonic()
            fsm.overlay.trigger("thinking", now)
            pet = getattr(fsm, "pet_audio", None)   # 等首字时的轻声好奇音，缓解僵硬
            if pet is not None:
                pet.trigger("curious", now)

    def on_action(action: str) -> None:
        fsm.overlay.trigger(action, time.monotonic())
        fsm.affect.on_tag(action, time.monotonic())
        if not music.enabled:
            fsm.moves.request_tag(action)

    try:
        await stream_speak(turn, text, llm, tts, duplex, stop_event,
                           lambda: turn == fsm.turn_id, fsm._on_speech_start, fsm._set_rms,
                           on_segment=note_segment, on_consumed=consumed.append, on_tag=on_action,
                           on_visible=fsm._reset_cues, on_thinking=thinking,
                           on_playback=fsm.dialogue_event if fsm.dialogue is not None else None,
                           interrupt=fsm._interrupt, lookup=fsm.facts.answer, await_playback=True)
    except TTSServiceError as exc:
        fsm.interrupt_turn(duplex)
        if fsm.dialogue is not None:
            fsm.dialogue("error", where="tts", message=str(exc))
        print(f"[TTS] 合成失败：{exc}", flush=True)
    except asyncio.CancelledError:
        if not fsm._interrupt.is_set():
            fsm.interrupt_turn(duplex)
        raise
    finally:
        if stop_event.is_set() and not fsm._interrupt.is_set():
            fsm.interrupt_turn(duplex)
        fsm._guard_until = (time.monotonic() + SPEAK_HANGOVER
                            if fsm._speech_guard else fsm._guard_until)
        if fsm.state is State.THINKING and turn == fsm.turn_id and not fsm._interrupt.is_set():
            fsm.dialogue_event("ready")  # 本轮没有可播放的 PCM。
        fsm._speech_guard, reply = False, " ".join(consumed)
        if reply and (note := getattr(llm, "note_heard", None)) is not None:
            note(text, reply)
        if not fsm._reply_parts and turn == fsm.turn_id and not fsm._interrupt.is_set():
            fsm._unspoken.clear()
        await asyncio.to_thread(append_turn, turn, getattr(llm, "engine", "local"), text, reply,
                                fsm._interrupt.is_set())
        print(f"[TURN] engine={getattr(llm, 'engine', 'local')} stt={' '.join(text.splitlines())}",
              flush=True)
        print(f"[REPLY] {' '.join(reply.splitlines()) or '（无回复）'}", flush=True)
