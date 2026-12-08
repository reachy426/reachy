"""Audio and vision live across interaction mode changes."""

import asyncio

from app.events import TeeQueue
from brain import vision_tool
from brain.runtime import ReachyFSM
from config import config


def open_io(session, duplex) -> None:
    session.duplex = duplex
    duplex.start()
    fsm = session.fsm = ReachyFSM(session.mini)
    fsm.facts.delegate = session._factory.get("agent")
    fsm._duplex = duplex
    if session.bus is not None:
        fsm.transcripts = TeeQueue(session.bus)
        fsm.dialogue = session._emit
    from walle_pet import WallePetEngine

    session.pet = WallePetEngine()
    if config.vision_enabled:
        session.vision = session._factory["vision"](config.camera_keywords, config.camera_index,
                                                   fps=config.vision_fps,
                                                   lost_seconds=config.vision_lost_seconds)
    vision_tool.attach(session.vision)
    source = session._factory.get("source")
    if source is None:
        from music.tap import start_source as source
    fsm.capture, audio_mode = source(fsm.dsp, config.music_audio_source, config.music_audio_device)
    if audio_mode != "mic":
        from motion.audio_dsp import BLACKHOLE_BAND

        fsm.dsp.configure(BLACKHOLE_BAND)


async def close_io(session) -> None:
    capture = session.fsm.capture if session.fsm is not None else None
    try:
        if capture is not None and hasattr(capture, "stop"):
            await asyncio.to_thread(capture.stop)
    finally:
        if session.vision is not None:
            session.vision.release()
            session.vision = None
            vision_tool.attach(None)
        if session.duplex is not None:
            session.duplex.stop()
