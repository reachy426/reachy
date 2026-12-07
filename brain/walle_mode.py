"""brain/walle_mode.py — WALL-E 桌面宠物模式：VAD / 视觉事件 → 拟声表情。

不加载 STT / LLM / TTS。Silero VAD 只做「突然的响声」检测，macOS Vision 的
人脸/猫类型决定 greet / love_cat；拟声播放期间与播放后 0.35s 内抑制触发，
并对 VAD 施加动态抬升阈值 —— 机器人自己的哨声绝不会触发自己的 surprised。
"""

from __future__ import annotations

import asyncio
import math
import random
import time

from brain.runtime import State
from brain.vad import VAD
from config import config
from music.tap import start_source
from robot.audio import rms

LOUD_RMS = 0.055         # 触发「突发声响」的帧 RMS
LOUD_FRAMES = 3          # 连续 3 帧（90ms）才算，避免单帧杂音
PLAY_TAIL = 0.35         # 播放结束后静默窗（s），防自激
GREET_COOLDOWN = 45.0
CAT_COOLDOWN = 25.0
CURIOUS_GAP = (22.0, 55.0)


async def run_walle(fsm, duplex, stop_event: asyncio.Event, vision, engine) -> None:
    """50Hz 主循环之外的事件循环：只改 engine 的触发时间线，不碰姿态。"""
    fsm._duplex = duplex
    fsm.capture, _mode = start_source(fsm.dsp, config.music_audio_source,
                                     config.music_audio_device)
    vad = VAD(mode=3, energy_threshold=max(0.02, LOUD_RMS * 0.6))
    fsm.vads = (vad,)
    now = time.monotonic()
    last_audio = 0.0
    last_greet = last_cat = -math.inf
    prev_kind = ""
    loud = 0
    next_curious = now + random.uniform(*CURIOUS_GAP)
    print(f"[WALLE] 宠物模式启动（VAD 门限 {LOUD_RMS:.3f}）", flush=True)
    while not stop_event.is_set():
        frame = await duplex.read(timeout=0.05)
        now = time.monotonic()
        if frame is not None:
            level = rms(frame)
            if fsm.capture is None:
                fsm.dsp.feed(frame, now)
            playing = duplex.is_playing or now - last_audio < PLAY_TAIL
            if not playing and level >= LOUD_RMS:
                loud += 1
            else:
                loud = 0
            if not playing and loud >= LOUD_FRAMES and vad.is_speech(frame):
                loud = 0
                if engine.trigger("surprised", now):
                    last_audio, next_curious = now, now + random.uniform(*CURIOUS_GAP)
                    print(f"[WALLE] 突发声响 → surprised（rms {level:.3f}）", flush=True)
            elif playing:
                vad.reset()          # 播放期清零 RNN 状态：不给自激留回路
        kind = vision.latest_kind() if vision is not None else ""
        if kind != prev_kind and kind:
            fsm.affect.on_speech(now)
        if kind == "face" and prev_kind != "face" and now - last_greet >= GREET_COOLDOWN:
            if engine.trigger("greet", now):
                last_greet = last_audio = now
                print("[WALLE] 初次看到人脸 → greet", flush=True)
        elif (kind == "cat" and now - last_cat >= CAT_COOLDOWN
                and engine.trigger("love_cat", now)):
            last_cat = last_audio = now
            print("[WALLE] 看到猫 → love_cat", flush=True)
        prev_kind = kind
        if kind:
            engine.note(now)
            next_curious = now + random.uniform(*CURIOUS_GAP)
        elif fsm.state is State.IDLE:
            if now - engine.last_interaction >= 90.0:
                if engine.maybe_yawn(now):
                    print("[WALLE] 90s 无交互 → yawn，进入低功耗呼吸", flush=True)
                    last_audio = now
            elif (now >= next_curious and not duplex.is_playing
                    and engine.trigger("curious", now)):
                last_audio = now
                next_curious = now + random.uniform(*CURIOUS_GAP)
                print("[WALLE] 好奇张望 → curious", flush=True)
        if loud == 0:
            vad.reset()
        await asyncio.sleep(0.005)


def attach(fsm, engine) -> None:
    """把宠物引擎挂进 FSM：motion_loop 据此取姿态并出队 PCM。"""
    fsm.pet_engine = engine
    fsm.state = State.IDLE
