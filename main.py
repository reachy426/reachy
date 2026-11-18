"""Reachy Mini FSM 总控：M2 语音对话闭环（麦克风→VAD→STT→DeepSeek→TTS→扬声器），动作循环(30Hz) 与对话循环两协程并发，舵机下发由动作循环独占。"""

from __future__ import annotations

import asyncio
import signal
import time
from enum import Enum, auto

import numpy as np

from brain.llm import DeepSeekChat
from brain.stt import STT
from brain.tts import TTS
from brain.vad import VAD
from motion.idle import IdleAnimation
from motion.talking import TalkingAnimation
from robot.audio import CHUNK_SAMPLES, Microphone, Speaker, rms
from robot.connection import ReachyConnection
from websockets.exceptions import ConnectionClosed


class State(Enum):
    IDLE = auto()
    LISTENING = auto()
    THINKING = auto()
    SPEAKING = auto()
    DANCING = auto()


SILENCE_FRAMES = 35          # 连续静默帧数 → 语音结束（约 1.05s，防止停顿抢话）
START_FRAMES = 3             # 连续语音帧数 → 判定开口（滤除孤立噪声）
MAX_UTTERANCE_FRAMES = 200   # 单次语音最大帧数（约 6s）
MOTION_HZ = 30.0


class ReachyFSM:
    def __init__(self, mini) -> None:
        self.mini = mini
        self.state = State.IDLE
        self.current_rms = 0.0
        self._idle = IdleAnimation(mini)
        self._talking = TalkingAnimation()

    def transition(self, new_state: State) -> None:
        if new_state is not self.state:
            print(f"[FSM] {self.state.name} → {new_state.name}", flush=True)
        self.state = new_state

    async def motion_loop(self, stop_event: asyncio.Event) -> None:
        t0 = time.monotonic()
        while not stop_event.is_set():
            t = time.monotonic() - t0
            if self.state is State.SPEAKING:
                head, antennas = self._talking.pose_at(t, self.current_rms)
            else:
                head, antennas = self._idle._pose_at(t)
            self.mini.set_target(head=head, antennas=antennas)
            await asyncio.sleep(1.0 / MOTION_HZ)

    async def dialogue_loop(self, mic, vad, stt, llm, tts, speaker, stop_event) -> None:
        """语音对话闭环：倾听→转写→LLM→合成→播放(带打断)。"""
        while not stop_event.is_set():
            self.transition(State.LISTENING)
            speech = await self._listen(mic, vad, stop_event)
            if stop_event.is_set() or speech is None:
                continue

            self.transition(State.THINKING)
            text = await stt.transcribe(speech)
            if not text:
                print("[STT] 未识别到有效文本，回到倾听", flush=True)
                continue
            print(f"[STT] 转写：{text}", flush=True)

            reply = ""
            first = True
            async for delta in llm.stream(text):
                if stop_event.is_set():
                    return
                if first and delta:
                    print(f"[LLM] 首字返回：{delta!r}", flush=True)
                    first = False
                reply += delta
            reply = reply.strip()
            if not reply:
                continue

            audio = await tts.synthesize(reply)
            if audio.size == 0:
                continue

            self.transition(State.SPEAKING)
            await self._speak(speaker, audio, mic, vad, stop_event)
            mic.drain()                # 清空回声残留
            await asyncio.sleep(0.3)   # 回声尾音衰减，避免自我触发

    async def _listen(self, mic, vad, stop_event) -> np.ndarray | None:
        """捕捉一段语音：连续 START_FRAMES 帧开口 → 连续静默 SILENCE_FRAMES 帧结束。"""
        frames = []
        silent = 0
        started = False
        run = 0
        while not stop_event.is_set():
            frame = await mic.read(timeout=0.5)
            if frame is None:
                continue
            if not started:
                frames.append(frame)
                if vad.is_speech(frame):
                    run += 1
                else:
                    run = 0
                    frames = frames[-START_FRAMES:]
                if run >= START_FRAMES:
                    started = True
                    print("[VAD] 检测到开口，开始录音", flush=True)
                continue
            frames.append(frame)
            if vad.is_speech(frame):
                silent = 0
            else:
                silent += 1
                if silent >= SILENCE_FRAMES:
                    break
            if len(frames) >= MAX_UTTERANCE_FRAMES:
                break
        return np.concatenate(frames) if started and frames else None

    async def _speak(self, speaker, audio, mic, vad, stop_event) -> None:
        speaker.start()
        mic.drain()  # 清空 THINKING 期间积压的旧帧，避免旧语音误判打断
        try:
            for i in range(0, audio.size, CHUNK_SAMPLES):
                if stop_event.is_set():
                    break
                for _ in range(4):  # 排空麦克风队列并检测打断
                    try:
                        frame = mic.read_nowait()
                    except asyncio.QueueEmpty:
                        break
                    if vad.is_speech(frame):
                        return
                chunk = audio[i:i + CHUNK_SAMPLES]
                self.current_rms = rms(chunk)
                await asyncio.to_thread(speaker.write, chunk)
        finally:
            speaker.stop()
            self.current_rms = 0.0


def _make_loop() -> tuple[asyncio.AbstractEventLoop, asyncio.Event]:
    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)
    stop_event = asyncio.Event()
    for sig in (signal.SIGINT, signal.SIGTERM):
        loop.add_signal_handler(sig, stop_event.set)
    return loop, stop_event


async def _run(mini, stop_event: asyncio.Event) -> None:
    mic = Microphone()
    speaker = Speaker()
    mic.start()
    vad = VAD()                        # 能量门限 0.005，兼顾人声与防底噪误触
    stt = await asyncio.to_thread(STT)  # 模型加载 ~2.5s，放线程避免阻塞
    tts = TTS()
    llm = DeepSeekChat()                # 未设 DEEPSEEK_API_KEY 会在此抛错

    fsm = ReachyFSM(mini)
    tasks = [
        asyncio.create_task(fsm.motion_loop(stop_event)),
        asyncio.create_task(fsm.dialogue_loop(mic, vad, stt, llm, tts, speaker, stop_event)),
    ]
    try:
        await asyncio.gather(*tasks)
    finally:
        for task in tasks:
            task.cancel()
        mic.stop()
        speaker.stop()


def main() -> None:
    conn = ReachyConnection()
    loop, stop_event = _make_loop()
    try:
        mini = conn.connect()  # 连接 + enable_motors + 上电软启动
        loop.run_until_complete(_run(mini, stop_event))
    except (ConnectionClosed, ConnectionError, OSError) as exc:
        print(f"[main] 连接断开，优雅退出：{type(exc).__name__}: {exc}", flush=True)
    finally:
        conn.safe_shutdown()   # cancel_move + 平滑归位
        loop.close()


if __name__ == "__main__":
    main()
