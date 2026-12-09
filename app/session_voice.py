"""Warm the independent voice engines before handing the microphone to VAD."""

import asyncio
from contextlib import suppress

from app.finish_task import finish
from brain.tts import LOCAL_TTS, make_local_tts, make_tts


async def start_voice(session, fsm, duplex, *, vad_listen=None, vad_speak=None,
                      stt=None, tts=None, llm=None, partial=False) -> None:
    failed = set()

    async def load(name, loader):
        try:
            await loader()
        except Exception:  # In music, unrelated voice features must still work.
            if not partial:
                raise
            failed.add(name)
    async def load_stt():
        if session.stt is None:
            session._emit("stage", stage="stt_load")
            model = await asyncio.to_thread(session._factory["stt"])
            if warmup := getattr(model, "warmup", None):
                await warmup()
            session.stt = model
        fsm.vads = (vad_listen or session._factory["vad"](energy_threshold=0.013),
                    vad_speak or session._factory["vad"](energy_threshold=0.048))

    async def load_tts():
        if session.tts is None:
            session._emit("stage", stage="tts_load")
            factory = session._factory["tts"]
            engine = await session._load_tts(factory)
            if factory is make_tts and getattr(engine, "engine", LOCAL_TTS) != LOCAL_TTS:
                from app.tts_fallback import StickyTTS

                engine = StickyTTS(engine, lambda: session._load_tts(make_local_tts), session._emit)
            session.tts = engine

    async def load_chat():
        if session.llm is None:
            model = llm if llm is not None else session._factory["chat"]()
            try:
                await model.warmup()
            except BaseException:
                if (close := getattr(model, "close", None)) is not None:
                    with suppress(Exception):
                        await finish(close())
                raise
            session.llm = model

    fsm.pet_audio = session.pet
    session.stt, session.tts = stt or session.stt, tts or session.tts
    capture = getattr(duplex, "capture_enabled", True)
    reader = None
    if capture:
        # Keep beat detection fed during warmup without starting two mic readers.
        reader = asyncio.create_task(session._read_music(fsm, duplex))
    try:
        async with asyncio.TaskGroup() as tasks:
            if capture:
                tasks.create_task(load("STT", load_stt))
            tasks.create_task(load("TTS", load_tts))
            tasks.create_task(load("LLM", load_chat))
    except ExceptionGroup as exc:
        if len(exc.exceptions) == 1:
            raise exc.exceptions[0] from None
        raise
    finally:
        if reader is not None:
            reader.cancel()
            await asyncio.gather(reader, return_exceptions=True)
    if failed:
        session.last_error = f"音乐照常播放；不可用：{', '.join(sorted(failed))}"
        session._emit("error", where="music_voice", message=session.last_error)
    session.voice_ready = not failed.intersection({"TTS", "LLM"})
    if capture:
        duplex.drain()
        read = session._read_music(fsm, duplex) if "STT" in failed else fsm.listen_loop(
            duplex, *fsm.vads, session.stt, session._stop, accept_chat=session.voice_ready)
        session._tasks.append(asyncio.create_task(read))
    if session.voice_ready:
        session._tasks.append(asyncio.create_task(fsm.respond_loop(duplex, session.llm, session.tts, session._stop)))
