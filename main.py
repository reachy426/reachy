"""Reachy Mini FSM 总控：全双工语音交互（turn_id 防回流 + 逐帧播放态 VAD 门限）。"""
import asyncio
import signal
import time
from enum import Enum, auto
import numpy as np
from brain.llm import MLXChat
from brain.hallucination import is_echo, norm_text
from brain.speak import stream_speak
from brain.stt import STT
from brain.tts import make_tts
from brain.vad import VAD
from config import config
from motion.dance import DanceAnimation, is_dance_command
from motion.gaze import GazeController
from motion.idle import IdleAnimation
from motion.talking import TalkingAnimation
from robot.audio import DuplexAudio
from robot.connection import ReachyConnection
from robot.vision import FaceTracker
class State(Enum):
    IDLE = auto()
    LISTENING = auto()
    THINKING = auto()
    SPEAKING = auto()
    DANCING = auto()
SILENCE_FRAMES = 13         # 句尾静音 ~390ms → 语音结束
PRE_ROLL_FRAMES = 7         # 开口前预录 ~210ms
START_FRAMES = 5            # 连续语音 ~150ms → 开口
SPEAK_START_FRAMES = 12      # 播报期打断需连续 ≥12 帧（~360ms）持续有效人声
SPEAK_HANGOVER = 0.7        # 整轮播完后的保护缓冲（秒）
MAX_UTTERANCE_FRAMES = 200  # 单次语音上限 ~6s（PCM 缓冲上限）
MOTION_HZ = 30.0
MIN_TRANSCRIPT_LEN = 2      # 过滤 ≤1 字无意义碎片
class ReachyFSM:
    def __init__(self, mini) -> None:
        self.mini = mini
        self.state = State.IDLE
        self.current_rms = 0.0
        self.turn_id = 0                          # 开口即自增，旧轮据此废弃
        self._speech_guard = False                # 播报期保护：整轮 TTS 期间锁定高门限
        self._guard_until = 0.0                   # 整轮播完后的 Hangover 截止时刻
        self._spoken_norm = ""                    # 机器人刚播内容（归一化），用于回声去重
        self.transcripts: asyncio.Queue[tuple[int, str]] = asyncio.Queue()
        self._idle = IdleAnimation(mini)
        self._talking = TalkingAnimation()
        self._dance = DanceAnimation(mini)
        self.gaze = GazeController(config.vision_max_yaw, config.vision_max_pitch,
                                   config.vision_dead_zone, config.vision_ema, config.vision_rate,
                                   config.vision_invert_yaw, config.vision_invert_pitch)
    def transition(self, new_state: State) -> None:
        if new_state is not self.state:
            print(f"[FSM] {self.state.name} → {new_state.name}", flush=True)
        self.state = new_state
    async def motion_loop(self, stop_event: asyncio.Event, vision: FaceTracker | None = None) -> None:
        t0 = last = time.monotonic()
        while not stop_event.is_set():
            now = time.monotonic()
            dt, last = min(now - last, 0.1), now
            t = now - t0
            if self.state is State.SPEAKING:
                head, antennas = self._talking.pose_at(t, self.current_rms)
                body, gain = 0.0, config.dialogue_gain
            elif self.state is State.DANCING:
                head, antennas, body = self._dance.pose_at(t)
                gain = 0.0  # 律动优先，暂停视觉覆盖
            else:
                head, antennas = self._idle._pose_at(t)
                body, gain = 0.0, config.idle_gain if self.state is State.IDLE else config.dialogue_gain
            if vision is not None and gain > 0.0:
                head = self.gaze.apply(head, vision.latest(), dt, gain)
            self.mini.set_target(head=head, antennas=antennas, body_yaw=body)
            await asyncio.sleep(1.0 / MOTION_HZ)
    async def listen_loop(self, duplex, vad_listen, vad_speak, stt, stop_event) -> None:
        while not stop_event.is_set():
            if self.state is State.DANCING:
                await asyncio.sleep(0.1)
                continue
            frames, preroll, started, run, silent = [], [], False, 0, 0
            turn = self.turn_id
            while not stop_event.is_set() and self.state is not State.DANCING:
                frame = await duplex.read(timeout=0.5)
                if frame is None:
                    continue
                preroll.append(frame)
                preroll = preroll[-PRE_ROLL_FRAMES:]
                now = time.monotonic()
                guard = not started and (self._speech_guard or now < self._guard_until or duplex.is_playing)
                vad, need = (vad_speak, SPEAK_START_FRAMES) if guard else (vad_listen, START_FRAMES)
                if not started:
                    run = run + 1 if vad.is_speech(frame) else 0
                    if run >= need:
                        started = True
                        self.turn_id += 1
                        turn = self.turn_id
                        duplex.clear_spk()
                        frames = preroll[-need:] if guard else preroll
                        print(f"[VAD] {'打断' if guard else '开口'}，turn={turn}，开始录音", flush=True)
                    continue
                frames.append(frame)
                silent = 0 if vad_listen.is_speech(frame) else silent + 1
                if silent >= SILENCE_FRAMES or len(frames) >= MAX_UTTERANCE_FRAMES:
                    break
            if not started or not frames:
                continue
            text = (await stt.transcribe(np.concatenate(frames)) or "").strip()
            if len(text) >= MIN_TRANSCRIPT_LEN and turn == self.turn_id:
                if is_echo(text, self._spoken_norm):
                    print(f"[STT] 丢弃回声文本：{text}", flush=True)
                else:
                    print(f"[STT] 转写：{text}", flush=True)
                    self.transcripts.put_nowait((turn, text))
    async def respond_loop(self, duplex, llm, tts, stop_event) -> None:
        while not stop_event.is_set():
            self.transition(State.LISTENING)
            turn, text = await self.transcripts.get()
            if stop_event.is_set():
                return
            if turn < self.turn_id:
                continue  # 过期轮，直接丢弃
            if is_dance_command(text):
                self.transition(State.DANCING)
                self.gaze.reset()
                await self._dance.session(duplex, stop_event)
                duplex.drain()
                continue
            await self._generate_and_speak(turn, text, llm, tts, duplex, stop_event)
    async def _generate_and_speak(self, turn, text, llm, tts, duplex, stop_event) -> None:
        if turn != self.turn_id:
            return
        self.transition(State.THINKING)
        try:
            await stream_speak(turn, text, llm, tts, duplex, stop_event,
                               lambda: turn == self.turn_id, self._on_speech_start, self._set_rms,
                               on_segment=self._note_spoken)
        finally:
            self._speech_guard = False
            self._guard_until = time.monotonic() + SPEAK_HANGOVER

    def _on_speech_start(self) -> None:
        self.transition(State.SPEAKING)
        self._speech_guard = True

    def _note_spoken(self, seg: str) -> None:  # 刚播内容(归一化)，供回声去重
        self._spoken_norm = (self._spoken_norm + norm_text(seg))[-256:]

    def _set_rms(self, value: float) -> None:
        self.current_rms = value
def _make_loop() -> tuple[asyncio.AbstractEventLoop, asyncio.Event]:
    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)
    stop_event = asyncio.Event()
    for sig in (signal.SIGINT, signal.SIGTERM):
        loop.add_signal_handler(sig, stop_event.set)
    return loop, stop_event
async def _run(mini, stop_event: asyncio.Event, *, duplex=None, vad_listen=None,
               vad_speak=None, stt=None, tts=None, llm=None) -> None:
    duplex = duplex if duplex is not None else DuplexAudio(gain=2.0)
    duplex.start()
    fsm = ReachyFSM(mini)
    vision = FaceTracker(config.camera_keywords, config.camera_index, fps=config.vision_fps,
                         lost_seconds=config.vision_lost_seconds) if config.vision_enabled else None
    tasks: list[asyncio.Task] = []
    try:
        vad_listen = vad_listen or VAD(energy_threshold=0.013)   # 倾听门限
        vad_speak = vad_speak or VAD(energy_threshold=0.048)    # 播放期门限（防自激）
        stt = stt or (await asyncio.to_thread(STT))              # whisper 加载放线程
        tts = tts or (await asyncio.to_thread(make_tts))         # Qwen3 Serena 加载放线程
        llm = llm or MLXChat()
        await llm.warmup()                             # 启动预热
        tasks = [
            asyncio.create_task(fsm.motion_loop(stop_event, vision)),
            asyncio.create_task(fsm.listen_loop(duplex, vad_listen, vad_speak, stt, stop_event)),
            asyncio.create_task(fsm.respond_loop(duplex, llm, tts, stop_event)),
        ]
        done, _ = await asyncio.wait([*tasks, asyncio.create_task(stop_event.wait())],
                                     return_when=asyncio.FIRST_COMPLETED)
        for t in done: t.result()  # 任一协程异常即冒泡
    finally:
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        if vision is not None:
            vision.release()
        duplex.stop()
def main() -> None:
    conn = ReachyConnection()
    loop, stop_event = _make_loop()
    try:
        mini = conn.connect()  # 连接 + enable_motors + 上电软启动
        loop.run_until_complete(_run(mini, stop_event))
    except Exception as exc:  # 含连接断开、初始化失败，均优雅退出
        print(f"[main] 优雅退出：{type(exc).__name__}: {exc}", flush=True)
    finally:
        conn.safe_shutdown()   # cancel_move + 平滑归位
        loop.close()
if __name__ == "__main__":
    main()
