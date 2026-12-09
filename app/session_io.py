"""Audio and vision live across interaction mode changes."""

import asyncio
import threading
from functools import partial

from app.events import TeeQueue
from app.finish_task import finish
from app.media_settings import CAMERA_ENABLED, MIC_ENABLED, enabled
from brain import vision_tool
from brain.music import music
from brain.runtime import ReachyFSM
from config import config


async def open_io(session, duplex) -> None:
    session.duplex = duplex
    if duplex is not None:
        duplex.muted = session.muted
        duplex.start()
    fsm = session.fsm = ReachyFSM(session.mini)
    fsm.facts.delegate = session._factory.get("agent")
    fsm._duplex = duplex
    fsm.hardware_lost = session._factory.get("hardware_lost")
    fsm.media_metadata = session._factory.get("media_metadata", True)
    if moves := session._factory.get("moves"):
        fsm.moves = moves()
    if session.bus is not None:
        fsm.transcripts = TeeQueue(session.bus)
        fsm.dialogue = session._emit
    from walle_pet import WallePetEngine

    session.pet = WallePetEngine()
    if enabled(CAMERA_ENABLED) and config.vision_enabled:
        session.vision = session._factory["vision"](config.camera_keywords, config.camera_index,
                                                   fps=config.vision_fps,
                                                   lost_seconds=config.vision_lost_seconds)
    vision_tool.attach(session.vision)
    cancelled = threading.Event()
    if "source" in session._factory:
        if (source := session._factory["source"]) is None:
            return
    else:
        from music.tap import prepare_source, start_prepared_source

        binary = await asyncio.to_thread(prepare_source, config.music_audio_source)
        source = partial(start_prepared_source, binary=binary, stop_requested=cancelled.is_set)
    opening = asyncio.create_task(_open_capture(fsm, source, cancelled))
    try:
        await asyncio.shield(opening)
    except asyncio.CancelledError:
        cancelled.set()

        async def settle() -> None:
            await asyncio.gather(opening, return_exceptions=True)

        await finish(settle())
        raise


async def _open_capture(fsm, source, cancelled) -> None:
    def start():
        if cancelled.is_set():
            return None, "mic"
        # An arbitrary legacy music input can itself be a hardware microphone.
        device = config.music_audio_device if enabled(MIC_ENABLED) else ""
        return source(fsm.dsp, config.music_audio_source, device)

    fsm.capture, audio_mode = await asyncio.to_thread(start)
    if audio_mode != "mic":
        from motion.audio_dsp import BLACKHOLE_BAND

        fsm.dsp.configure(BLACKHOLE_BAND)


async def reset_io(session) -> None:
    try:
        await halt(session)
    finally:
        try:
            await close_io(session)
        finally:
            session.fsm = session.duplex = None
            session.mode = None


async def halt(session) -> None:
    session.voice_ready = False
    watcher, session._watcher = session._watcher, None
    if watcher is not None and watcher is not asyncio.current_task():
        watcher.cancel()
        await asyncio.gather(watcher, return_exceptions=True)
    session._stop.set()
    fsm, duplex = session.fsm, session.duplex
    if fsm is not None and duplex is not None:
        try:
            fsm.interrupt_turn(duplex)
        except Exception as exc:  # noqa: BLE001 — 停止链路尽力而为
            print(f"[SESSION] 中断清理失败：{type(exc).__name__}: {exc}", flush=True)
    tasks = session._tasks + ([session._preview] if session._preview is not None else [])
    for task in tasks:
        task.cancel()
    await asyncio.gather(*tasks, return_exceptions=True)
    session._tasks = []
    if fsm is not None:
        while not fsm.transcripts.empty():
            fsm.transcripts.get_nowait()


async def close_chat(session) -> None:
    llm, session.llm = session.llm, None
    if llm is not None and hasattr(llm, "close"):
        await llm.close()


async def close_session(session) -> None:
    had_mode = session.mode is not None
    try:
        await reset_io(session)
    finally:
        tts, fx = session.tts, session.fx
        session.tts = session.fx = session.stt = None
        if had_mode or music.enabled:
            session.music(False)
        try:
            if tts is not None and hasattr(tts, "close"):
                await tts.close()
        finally:
            try:
                if fx is not None:
                    fx.close()
            finally:
                await close_chat(session)
        if had_mode:
            session._emit("stage", stage="session_stopped")


async def close_io(session) -> None:
    capture = session.fsm.capture if session.fsm is not None else None
    try:
        if capture is not None and hasattr(capture, "stop"):
            await asyncio.to_thread(capture.stop)
    finally:
        try:
            if session.vision is not None:
                session.vision.release()
        finally:
            session.vision = None
            vision_tool.attach(None)
            if session.duplex is not None:
                session.duplex.stop()
