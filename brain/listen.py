"""Capture follow-up questions during playback without cutting the current speaker."""

import asyncio
import time

import numpy as np

from brain.hallucination import is_echo, norm_text
from brain.music import music
from brain.music_intent import handle as handle_music
from brain.prosody import VoiceMeter
from config import config
from motion.player import catalog_tag
from robot.audio import rms

_STOP_SPEECH = frozenset({"停一下", "请停一下", "等一下", "请等一下", "停下", "停止", "停止说话",
                          "别说了", "別說了", "不要说了", "不要說了", "stop", "stoptalking"})


async def listen(fsm, duplex, vad_listen, vad_speak, stt, stop_event, *, accept_chat=True) -> None:
    from brain.runtime import (
        MAX_UTTERANCE_FRAMES,
        PRE_ROLL_FRAMES,
        SPEAK_START_FRAMES,
        START_FRAMES,
        State,
    )

    fsm.vads, fsm._duplex = (vad_listen, vad_speak), duplex
    prev_vad = None
    meter = VoiceMeter()

    def begin(level: float) -> int:
        fsm.turn_id += 1
        fsm.interrupt_turn(duplex, keep_unspoken=fsm.state is not State.SPEAKING)
        if not music.enabled:
            fsm.dialogue_event("listening", level=level)
        now = time.monotonic()
        fsm.overlay.trigger("heard", now)
        fsm.body.nudge(now, 2)
        return fsm.turn_id

    while not stop_event.is_set():
        if fsm.state is State.DANCING:
            prev_vad = None
            await asyncio.sleep(0.1)
            continue
        frames, preroll = [], []
        guarded = False
        run = silent = 0
        turn, stop_serial, next_meter = fsm.turn_id, fsm._speech_stop, 0.0
        while not stop_event.is_set() and fsm.state is not State.DANCING:
            frame = await duplex.read(timeout=0.5)
            if frame is None:
                continue
            fsm.mic_rms = rms(frame)
            if fsm.capture is None:
                fsm.dsp.feed(frame, time.monotonic())
            if not frames:
                preroll = (preroll + [frame])[-(PRE_ROLL_FRAMES + SPEAK_START_FRAMES):]
                guarded = fsm._speech_guard or time.monotonic() < fsm._guard_until or duplex.is_playing
                if guarded:
                    fsm._voice_until = time.monotonic() + 0.5
                vad, need = (vad_speak, SPEAK_START_FRAMES) if guarded else (vad_listen, START_FRAMES)
                if vad is not prev_vad:
                    vad.reset()
                    prev_vad, run = vad, 0
                loud = fsm.mic_rms >= config.vad_min_rms
                run = run + 1 if vad.is_speech(frame) and loud else 0
                if run >= need:
                    stop_serial = fsm._speech_stop
                    turn = None if guarded or music.enabled else begin(fsm.mic_rms)
                    vad_listen.reset()
                    prev_vad = vad_listen
                    meter.level = 0.0
                    frames = preroll if guarded else preroll[-PRE_ROLL_FRAMES:]
                continue
            frames.append(frame)
            if (not guarded and not music.enabled and fsm.dialogue is not None
                    and (now := time.monotonic()) >= next_meter):
                level = fsm.mic_rms
                fsm.dialogue_event("input", level=level, **meter.features(np.concatenate(frames[-2:]), level))
                next_meter = now + 0.075
            silent = 0 if vad_listen.is_speech(frame) else silent + 1
            if silent >= config.vad_silence_frames or len(frames) >= MAX_UTTERANCE_FRAMES:
                break
        if stop_event.is_set() or not frames:
            continue
        if not guarded and not music.enabled:
            fsm.dialogue_event("recognizing")
        audio = np.concatenate(frames)
        text = (await stt.transcribe(audio) or "").strip()
        if (stop_event.is_set() or stop_serial != fsm._speech_stop or fsm.state is State.DANCING
                or (turn is not None and turn != fsm.turn_id)):
            continue
        if not guarded and not music.enabled:
            fsm.dialogue_event("ready")
        if len(text) < 2:
            continue
        if is_echo(text, fsm._spoken_norm, approximate=guarded):
            print("[STT] 丢弃回声文本", flush=True)
            continue
        in_music = music.enabled
        if guarded and not in_music and norm_text(text) in _STOP_SPEECH:
            fsm.stop_speaking(duplex)
            print("[VAD] 用户叫停播报", flush=True)
            continue
        if not in_music:
            if heard := catalog_tag(text):
                fsm.moves.request(*heard)
            else:
                fsm.moves.request_heard(getattr(stt, "last_emotion", None))
            if music.enter_phrase(text):
                print("[MUSIC] 本地直通：进入听歌模式", flush=True)
                music.enter()
                continue
        energy = max((rms(frame) for frame in frames), default=0.0)
        fsm.dialogue_event("transcript", text=text, level=energy, emotion=getattr(stt, "last_emotion", None))
        if (in_music and handle_music(fsm, text)) or not accept_chat:
            continue
        print(f"[STT] 转写：{text}", flush=True)
        fsm.affect.on_speech(time.monotonic())
        fsm.transcripts.put_nowait((turn, text if turn is None else fsm._unspoken.append(text, time.monotonic())))
