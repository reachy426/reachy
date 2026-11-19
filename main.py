"""Reachy Mini FSM 总控：全双工语音交互（动作/监听/消费三协程并发，XMOS 硬件 AEC）。"""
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
from motion.dance import DanceAnimation, is_dance_command
from robot.audio import SAMPLE_RATE, DuplexAudio, rms
from robot.connection import ReachyConnection
from websockets.exceptions import ConnectionClosed
class State(Enum):
    IDLE = auto()
    LISTENING = auto()
    THINKING = auto()
    SPEAKING = auto()
    DANCING = auto()

SILENCE_FRAMES = 35          # 连续静默 → 语音结束（约 1.05s）
START_FRAMES = 5             # 连续语音 → 开口（约 150ms）
SPEAK_START_FRAMES = 6       # SPEAKING 期间开口判定（约 180ms，防自激）
MAX_UTTERANCE_FRAMES = 200   # 单次语音上限（约 6s）
MOTION_HZ = 30.0
MIN_TRANSCRIPT_LEN = 2       # 过滤 ≤1 字无意义碎片
SPEAK_BLIND_SECONDS = 0.4    # 进入 SPEAKING 后屏蔽打断检测的盲区

class ReachyFSM:
    def __init__(self, mini) -> None:
        self.mini = mini
        self.state = State.IDLE
        self.current_rms = 0.0
        self.transcripts: asyncio.Queue[str] = asyncio.Queue()
        self._idle = IdleAnimation(mini)
        self._talking = TalkingAnimation()
        self._dance = DanceAnimation(mini)
        self._speak_started_at: float | None = None  # 进入 SPEAKING 时间戳（每次只记一次）
    def transition(self, new_state: State) -> None:
        if new_state is State.SPEAKING and new_state is not self.state:
            self._speak_started_at = time.monotonic()  # 仅进入 SPEAKING 时记一次
        if new_state is not self.state:
            print(f"[FSM] {self.state.name} → {new_state.name}", flush=True)
        self.state = new_state
    async def motion_loop(self, stop_event: asyncio.Event) -> None:
        t0 = time.monotonic()
        while not stop_event.is_set():
            t = time.monotonic() - t0
            body = 0.0
            if self.state is State.SPEAKING:
                head, antennas = self._talking.pose_at(t, self.current_rms)
            elif self.state is State.DANCING:
                head, antennas, body = self._dance.pose_at(t)
            else:
                head, antennas = self._idle._pose_at(t)
            self.mini.set_target(head=head, antennas=antennas, body_yaw=body)
            await asyncio.sleep(1.0 / MOTION_HZ)
    async def listen_loop(self, duplex, vad_listen, vad_speak, stt, stop_event) -> None:
        while not stop_event.is_set():
            if self.state is State.DANCING:
                await asyncio.sleep(0.1)  # 跳舞期间让出麦克风给律动
                continue
            speaking = self.state is State.SPEAKING
            vad = vad_speak if speaking else vad_listen   # 播音期抬高门限防自激
            start_frames = SPEAK_START_FRAMES if speaking else START_FRAMES
            frames, started, run, silent = [], False, 0, 0
            while not stop_event.is_set():
                if self.state is State.DANCING:
                    break
                frame = await duplex.read(timeout=0.5)
                if frame is None:
                    continue
                if (self.state is State.SPEAKING and self._speak_started_at is not None
                        and time.monotonic() - self._speak_started_at < SPEAK_BLIND_SECONDS):
                    continue  # 起播 0.4s 盲区：丢弃帧，防自激打断
                if not started:
                    frames.append(frame)
                    run = run + 1 if vad.is_speech(frame) else 0
                    if run == 0:
                        frames = frames[-start_frames:]
                    if run >= start_frames:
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
            if not started or not frames:
                continue
            text = await stt.transcribe(np.concatenate(frames))
            if text and len(text.strip()) >= MIN_TRANSCRIPT_LEN:
                print(f"[STT] 转写：{text}", flush=True)
                self.transcripts.put_nowait(text)
    async def respond_loop(self, duplex, llm, tts, stop_event) -> None:
        while not stop_event.is_set():
            self.transition(State.LISTENING)
            text = await self.transcripts.get()
            if stop_event.is_set():
                return
            if is_dance_command(text):
                self.transition(State.DANCING)
                await self._dance.session(duplex, stop_event)
                duplex.drain()
                continue
            gen = asyncio.create_task(self._generate_and_speak(text, llm, tts, duplex, stop_event))
            nxt = asyncio.create_task(self.transcripts.get())
            done, _ = await asyncio.wait((gen, nxt), return_when=asyncio.FIRST_COMPLETED)
            if nxt in done:
                new_text = nxt.result()
                gen.cancel()
                await asyncio.gather(gen, return_exceptions=True)
                duplex.clear_spk()  # 打断：立即清空播放队列
                self.transcripts.put_nowait(new_text)  # 交回队列，下轮处理最新转写
            else:
                nxt.cancel()
                await asyncio.gather(nxt, return_exceptions=True)
    async def _generate_and_speak(self, text, llm, tts, duplex, stop_event) -> None:
        self.transition(State.THINKING)
        q: asyncio.Queue[str | None] = asyncio.Queue()
        async def _stream() -> None:
            n = 0
            async for seg in llm.stream_sentences(text):
                n += 1
                if n == 1:
                    print(f"[LLM] 首句：{seg!r}", flush=True)
                q.put_nowait(seg)
            q.put_nowait(None)
        async def _speaker() -> None:
            while True:
                seg = await q.get()
                if seg is None:
                    return
                first = True
                total = 0
                async for chunk in tts.stream(seg):
                    if stop_event.is_set():
                        return
                    if chunk.size == 0:
                        continue
                    if first:
                        first = False
                        self.transition(State.SPEAKING)
                        print(f"[TTS] 播放设备: {duplex.device_name}", flush=True)
                    total += chunk.size
                    self.current_rms = rms(chunk)
                    await duplex.write(chunk)
                if first:
                    continue  # 合成失败无音频，留在 THINKING 等下一句
                print(f"[TTS] 播放时长: {total / SAMPLE_RATE:.1f}s", flush=True)
                self.current_rms = 0.0
        await asyncio.gather(_stream(), _speaker())
def _make_loop() -> tuple[asyncio.AbstractEventLoop, asyncio.Event]:
    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)
    stop_event = asyncio.Event()
    for sig in (signal.SIGINT, signal.SIGTERM):
        loop.add_signal_handler(sig, stop_event.set)
    return loop, stop_event
async def _run(mini, stop_event: asyncio.Event) -> None:
    duplex = DuplexAudio(gain=2.0)
    duplex.start()
    vad_listen = VAD(energy_threshold=0.013)  # 倾听门限
    vad_speak = VAD(energy_threshold=0.048)   # 播音期门限（防自激，信任 XMOS 硬件 AEC）
    stt = await asyncio.to_thread(STT)  # 模型加载 ~2.5s，放线程避免阻塞
    tts = TTS()
    llm = DeepSeekChat()                # 未设 DEEPSEEK_API_KEY 会在此抛错
    fsm = ReachyFSM(mini)
    tasks = [
        asyncio.create_task(fsm.motion_loop(stop_event)),
        asyncio.create_task(fsm.listen_loop(duplex, vad_listen, vad_speak, stt, stop_event)),
        asyncio.create_task(fsm.respond_loop(duplex, llm, tts, stop_event)),
    ]
    try:
        await asyncio.gather(*tasks)
    finally:
        for task in tasks:
            task.cancel()
        duplex.stop()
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
