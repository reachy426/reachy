"""Reachy dialogue FSM: turn cancellation, playback and bounded motion."""
import asyncio
import time
from enum import Enum, auto

import numpy as np

from brain.dialogue_log import append_turn
from brain.hallucination import is_echo, norm_text
from brain.speak import stream_speak
from brain.unspoken import Unspoken
from config import config
from motion.affect import Affect
from motion.dance import DanceAnimation, is_dance_command
from motion.gaze import GazeController
from motion.idle import IdleAnimation
from motion.mixer import MotionMixer
from motion.talking import BodyCue, GestureOverlay, HeadLimiter, TalkingAnimation
from robot.vision import FaceTracker


class State(Enum):
    IDLE = auto()
    LISTENING = auto()
    THINKING = auto()
    SPEAKING = auto()
    DANCING = auto()
PRE_ROLL_FRAMES, START_FRAMES, SPEAK_START_FRAMES = 7, 5, 12
SPEAK_HANGOVER = 0.7
MAX_UTTERANCE_FRAMES = max(1, int(config.vad_max_speech_sec / 0.03))  # 15s 默认，env 可调
class ReachyFSM:
    def __init__(self, mini) -> None:
        self.mini = mini
        self.state = State.IDLE
        self.current_rms = 0.0
        self.turn_id = 0
        self._speech_guard = False
        self._guard_until = 0.0
        self._spoken_norm = ""
        self._unspoken = Unspoken()
        self.transcripts: asyncio.Queue[tuple[int, str]] = asyncio.Queue()
        self._idle = IdleAnimation(mini)
        self._talking = TalkingAnimation()
        self.overlay, self.body, self.head_limit = GestureOverlay(), BodyCue(), HeadLimiter()
        self._reply_parts: list[str] = []
        self._interrupt = asyncio.Event()
        self.vads: tuple = ()
        self._dance = DanceAnimation(mini)
        self.gaze = GazeController(config.vision_max_yaw, config.vision_max_pitch,
                                   config.vision_dead_zone, config.vision_ema, config.vision_rate,
                                   config.vision_invert_yaw, config.vision_invert_pitch)
        self.affect = Affect(config.affect_doze_after, config.affect_valence_tau, config.affect_arousal_tau, now=time.monotonic())
        self.mixer = MotionMixer(self._idle, self._talking, self.gaze, self.overlay, self.body,
                                 self.head_limit, self.affect, hz=config.mixer_hz)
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
            self.affect.update(now)  # 情绪衰减/打盹判定
            if self.state is State.DANCING:
                head, antennas, body = self._dance.pose_at(t)
                self.mini.set_target(head=self.head_limit.apply(head, dt), antennas=antennas, body_yaw=body)
            else:
                gain = config.idle_gain if self.state is State.IDLE else config.dialogue_gain
                head, antennas, body = self.mixer.compose(
                    now, dt, t, speaking=self.state is State.SPEAKING, rms=self.current_rms,
                    face=vision.latest() if vision is not None else None, gaze_gain=gain)
                self.mini.set_target(head=head, antennas=antennas, body_yaw=body)
            await asyncio.sleep(self.mixer.period)
    async def listen_loop(self, duplex, vad_listen, vad_speak, stt, stop_event) -> None:
        self.vads = (vad_listen, vad_speak)
        prev_vad = None
        while not stop_event.is_set():
            if self.state is State.DANCING:
                prev_vad = None
                await asyncio.sleep(0.1)
                continue
            frames, preroll, started, run, silent, turn = [], [], False, 0, 0, self.turn_id
            while not stop_event.is_set() and self.state is not State.DANCING:
                frame = await duplex.read(timeout=0.5)
                if frame is None:
                    continue
                preroll = (preroll + [frame])[-(PRE_ROLL_FRAMES + SPEAK_START_FRAMES):]
                guard = not started and (self._speech_guard or time.monotonic() < self._guard_until or duplex.is_playing)
                vad, need = (vad_speak, SPEAK_START_FRAMES) if guard else (vad_listen, START_FRAMES)
                if vad is not prev_vad:
                    vad.reset()
                    prev_vad, run = vad, 0
                if not started:
                    loud = float(np.sqrt(np.mean(np.square(frame)))) >= config.vad_min_rms
                    run = run + 1 if vad.is_speech(frame) and loud else 0
                    if run >= need:
                        started = True
                        self.turn_id = turn = self.turn_id + 1
                        self.interrupt_turn(duplex, keep_unspoken=not guard and self.state is not State.SPEAKING)
                        prev_vad = vad_listen
                        frames = preroll if guard else preroll[-PRE_ROLL_FRAMES:]
                        now = time.monotonic()
                        self.overlay.trigger("heard", now); self.body.nudge(now, 2)
                        if guard:  # 仅真实打断播报才算交互；空闲杂音不重置打盹计时
                            self.affect.on_interrupt(now)
                        print(f"[VAD] {'打断' if guard else '开口'}，turn={turn}，开始录音", flush=True)
                    continue
                frames.append(frame)
                silent = 0 if vad_listen.is_speech(frame) else silent + 1
                if silent >= config.vad_silence_frames or len(frames) >= MAX_UTTERANCE_FRAMES:
                    break
            if stop_event.is_set() or not started or not frames:
                continue
            text = (await stt.transcribe(np.concatenate(frames)) or "").strip()
            if len(text) >= 2 and turn == self.turn_id:  # 过滤单字碎片
                if is_echo(text, self._spoken_norm):
                    print(f"[STT] 丢弃回声文本：{text}", flush=True)
                else:
                    print(f"[STT] 转写：{text}", flush=True)
                    self.affect.on_speech(time.monotonic())  # 仅有效文本唤醒/重置打盹
                    self.transcripts.put_nowait((turn, self._unspoken.append(text, time.monotonic())))
    async def respond_loop(self, duplex, llm, tts, stop_event) -> None:
        while not stop_event.is_set():
            self.transition(State.LISTENING)
            turn, text = await self.transcripts.get()
            if stop_event.is_set():
                return
            if turn < self.turn_id:
                continue  # 过期轮，直接丢弃
            if is_dance_command(text):
                self.transition(State.DANCING); self.interrupt_turn(duplex); self.gaze.reset()
                await self._dance.session(duplex, stop_event); duplex.drain()
                continue
            await self._generate_and_speak(turn, text, llm, tts, duplex, stop_event)
    async def _generate_and_speak(self, turn, text, llm, tts, duplex, stop_event) -> None:
        if turn != self.turn_id:
            return
        self._interrupt = asyncio.Event()
        self._reply_parts = []
        self.transition(State.THINKING)

        def note_segment(segment: str) -> None:
            self._reply_parts.append(segment)
            self._note_spoken(segment)

        def thinking() -> None:
            if self.state is State.THINKING:
                self.overlay.trigger("thinking", time.monotonic())

        def on_action(action: str) -> None:
            self.overlay.trigger(action, time.monotonic()); self.affect.on_tag(action, time.monotonic())

        try:
            await stream_speak(turn, text, llm, tts, duplex, stop_event,
                               lambda: turn == self.turn_id, self._on_speech_start, self._set_rms,
                               on_segment=note_segment, on_tag=on_action,
                               on_visible=self._reset_cues, on_thinking=thinking, interrupt=self._interrupt)
        except asyncio.CancelledError:
            if not self._interrupt.is_set():
                self.interrupt_turn(duplex)
            raise
        finally:
            if stop_event.is_set() and not self._interrupt.is_set():
                self.interrupt_turn(duplex)
            self._guard_until = time.monotonic() + SPEAK_HANGOVER if self._speech_guard else self._guard_until
            self._speech_guard = False
            reply = "".join(self._reply_parts)
            if not reply and turn == self.turn_id and not self._interrupt.is_set():
                self._unspoken.clear()
            await asyncio.to_thread(append_turn, turn, getattr(llm, "engine", "local"), text, reply,
                                    self._interrupt.is_set())
            print(f"[TURN] engine={getattr(llm, 'engine', 'local')} stt={' '.join(text.splitlines())} "
                  f"reply={' '.join(reply.splitlines())[:40]}", flush=True)

    def _reset_cues(self) -> None:
        self.overlay.reset()
        for detector in self.vads:
            detector.reset()

    def interrupt_turn(self, duplex, *, keep_unspoken: bool = False) -> None:
        if not keep_unspoken:
            self._unspoken.clear()
        self._interrupt.set()
        duplex.clear_spk()
        self.body.reset()
        self._reset_cues()

    def _on_speech_start(self) -> None:
        now = time.monotonic()
        self.overlay.trigger("speak", now); self.body.nudge(now, 4); self.affect.on_speech(now)
        self._unspoken.clear()
        self.transition(State.SPEAKING)
        self._speech_guard = True

    def _note_spoken(self, seg: str) -> None:  # 刚播内容(归一化)，供回声去重
        self._spoken_norm = (self._spoken_norm + norm_text(seg))[-256:]
    def _set_rms(self, value: float) -> None:
        self.current_rms = value
