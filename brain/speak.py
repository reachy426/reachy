"""LLM sentences → TTS PCM → duplex playback, guarded by turn ownership."""
from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from contextlib import aclosing
from functools import partial

from brain import tags
from brain.prosody import VoiceMeter
from brain.tts import TTSServiceError
from robot.audio import rms

THINK_DELAY = 0.450


async def wait_for_playback(duplex) -> None:
    if boundary := getattr(duplex, "write_boundary", None):
        consumed = asyncio.Event()
        await boundary(consumed.set)
        async with asyncio.timeout(5):
            await consumed.wait()


async def stream_speak(turn: int, text: str, llm, tts, duplex, stop_event: asyncio.Event,
                       is_current: Callable[[], bool], on_start: Callable[[], None],
                       set_rms: Callable[[float], None],
                       on_segment: Callable[[str], None] | None = None, *,
                       on_consumed: Callable[[str], None] | None = None,
                       on_tag: Callable[[str], None] | None = None,
                       on_visible: Callable[[], None] | None = None,
                       on_thinking: Callable[[], None] | None = None,
                       on_playback: Callable[..., None] | None = None,
                       interrupt: asyncio.Event | None = None,
                       lookup: Callable[[str], Awaitable[str | None]] | None = None,
                       await_playback: bool = False) -> bool:
    q: asyncio.Queue[str | None] = asyncio.Queue()

    cancelled = thought = seen = False
    first = True

    def active() -> bool:
        return not cancelled and not stop_event.is_set() and (interrupt is None or not interrupt.is_set()) and is_current()

    def think() -> None:
        nonlocal thought
        if on_thinking is not None and not (seen or thought) and active():
            thought = True
            on_thinking()

    timer = asyncio.get_running_loop().call_later(THINK_DELAY, think) if on_thinking is not None else None

    def cancel_thinking() -> None:
        if timer is not None:
            timer.cancel()

    def visible() -> None:
        nonlocal on_visible, seen
        seen = True
        cancel_thinking()
        if on_visible is not None and active():
            notify, on_visible = on_visible, None
            notify()

    def emit(action: str) -> None:
        if on_tag is not None and active():
            on_tag(action)

    async def _stream() -> None:
        try:
            if lookup is not None and (answer := await lookup(text)) is not None:
                if active():
                    visible()
                    q.put_nowait(answer)
                return
            speech = getattr(llm, "speech_segments", None)
            if speech:
                stream = speech(text, visible, on_search=think)
            else:
                stream = llm.stream_sentences(text)
            async with aclosing(stream) as segments:
                async for seg in segments:
                    if not active():
                        return
                    if tags.strip(seg):
                        visible()
                    q.put_nowait(seg)
        finally:
            cancel_thinking()
            q.put_nowait(None)

    async def _speaker() -> None:
        pending = ""
        meter = VoiceMeter()
        short_chars = 5  # 小于该长度的分句先拼给下一句，避免 2–4 字短句单独合成导致口音漂移

        marked_write = getattr(duplex, "write_marked", None)
        boundary = getattr(duplex, "write_boundary", None)
        captions = on_playback is not None and marked_write is not None and boundary is not None

        def played(phase: str, cue: str, level: float, action: str | None = None, **signal) -> None:
            if active() and on_playback is not None:
                on_playback(phase, text=cue, level=level, **signal)
            if action is not None:
                emit(action)

        def finished(plain: str) -> None:
            if not active():
                return
            if on_consumed is not None:
                on_consumed(plain)
            if captions:
                played("ready", "", 0.0)

        async def play(plain: str, action: str | None) -> None:
            nonlocal first
            if not any(ch.isalnum() for ch in plain):
                if action:
                    emit(action)
                return
            if on_segment is not None:
                on_segment(plain)
            began = False
            async with aclosing(tts.stream(plain)) as chunks:
                async for chunk in chunks:
                    if not active():
                        return
                    if chunk.size == 0:
                        continue
                    if first:
                        first = False
                        visible()
                        on_start()
                    level = rms(chunk)
                    set_rms(level)
                    if captions and marked_write is not None:
                        phase = "output" if began else "caption"
                        signal = meter.features(chunk, level)
                        await marked_write(chunk, partial(played, phase, plain if not began else "", level, action,
                                                          **signal))
                    elif marked_write is not None and action and on_tag:
                        await marked_write(chunk, partial(emit, action))
                    else:
                        await duplex.write(chunk)
                        if action:
                            emit(action)
                    began = True
                    action = None
            if began and active() and boundary is not None and (captions or on_consumed is not None):
                await boundary(partial(finished, plain))

        while (seg := await q.get()) is not None and active():
            plain, action = tags.split(seg)
            if not any(ch.isalnum() for ch in plain):
                if action:
                    emit(action)
                continue
            if action is None and sum(ch.isalnum() for ch in plain) < short_chars:
                pending += plain  # 无标签短句先攒着，避免单独合成口音漂移
                continue
            await play(pending + plain, action)
            pending = ""
        if pending and active():
            await play(pending, None)
        if await_playback and not first and active():
            await wait_for_playback(duplex)

    workers = [asyncio.create_task(coro) for coro in (_stream(), _speaker())]
    speaking = asyncio.gather(*workers)
    guards = [asyncio.create_task(event.wait()) for event in (stop_event, interrupt) if event is not None]
    try:
        done, _ = await asyncio.wait([speaking, *guards], return_when=asyncio.FIRST_COMPLETED)
        if speaking in done:
            speaking.result()
    except asyncio.CancelledError:
        cancelled = True
        raise
    except TTSServiceError:
        cancelled = True
        duplex.clear_spk()
        raise
    except Exception as exc:  # noqa: BLE001 — LLM/TTS failures cannot take down the FSM.
        cancelled = True
        print(f"[LLM] 流中断({type(exc).__name__})：{exc}", flush=True)
    finally:
        cancel_thinking()
        for task in (*workers, *guards):
            task.cancel()
        await asyncio.gather(speaking, *workers, *guards, return_exceptions=True)
        set_rms(0.0)
        if cancelled and on_playback is not None:
            on_playback("interrupted")
    return not first and active()
