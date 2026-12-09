"""Warm the independent voice engines before handing the microphone to VAD."""

import asyncio
from contextlib import suppress

from app.finish_task import finish
from brain.tts import LOCAL_TTS, make_local_tts, make_tts


async def start_voice(session, fsm, duplex, *, vad_listen=None, vad_speak=None,
                      stt=None, tts=None, llm=None) -> None:
    async def load_stt():
        if session.stt is None:
            session._emit("stage", stage="stt_load")
            model = await asyncio.to_thread(session._factory["stt"])
            if warmup := getattr(model, "warmup", None):
                await warmup()
            session.stt = model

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
        fsm.vads = (vad_listen or session._factory["vad"](energy_threshold=0.013),
                    vad_speak or session._factory["vad"](energy_threshold=0.048))
        # Keep beat detection fed during warmup without starting two mic readers.
        reader = asyncio.create_task(session._read_music(fsm, duplex))
    try:
        async with asyncio.TaskGroup() as tasks:
            if capture:
                tasks.create_task(load_stt())
            tasks.create_task(load_tts())
            tasks.create_task(load_chat())
    except ExceptionGroup as exc:
        if len(exc.exceptions) == 1:
            raise exc.exceptions[0] from None
        raise
    finally:
        if reader is not None:
            reader.cancel()
            await asyncio.gather(reader, return_exceptions=True)
    if capture:
        duplex.drain()
        session._tasks.append(asyncio.create_task(fsm.listen_loop(duplex, *fsm.vads, session.stt, session._stop)))
    session._tasks.append(asyncio.create_task(fsm.respond_loop(duplex, session.llm, session.tts, session._stop)))
