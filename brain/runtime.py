"""Reachy dialogue FSM: turn cancellation, playback and bounded motion."""
import asyncio
import time
from collections.abc import Callable
from enum import Enum, auto

from brain.facts import FactQueries
from brain.hallucination import norm_text
from brain.music import music
from brain.unspoken import Unspoken
from config import config, motion_mixer_hz
from motion.affect import Affect
from motion.dance import DanceAnimation, is_dance_command
from motion.dsp_factory import BLACKHOLE_BAND, LOW_BAND, make_dsp
from motion.gaze import GazeController
from motion.idle import IdleAnimation
from motion.mixer import MotionMixer
from motion.player import MovePlayer
from motion.talking import BodyCue, GestureOverlay, HeadLimiter, TalkingAnimation
from motion.think import ThinkLayer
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
        self.hardware_lost: Callable[[object, Exception], None] | None = None
        self.hardware_attached_at: float | None = None
        self.state = State.IDLE
        self.current_rms = self.mic_rms = 0.0
        self.turn_id = self._speech_stop = 0
        self.dialogue = None
        self.facts = FactQueries()
        self.voice_output = asyncio.Lock()
        self._speech_guard = False
        self._guard_until = 0.0
        self._spoken_norm = ""
        self._unspoken = Unspoken()
        # A deferred transcript gets a turn ID only after the speaker releases playback.
        self.transcripts: asyncio.Queue[tuple[int | None, str]] = asyncio.Queue()
        self._duplex = None
        self.dsp = make_dsp(BLACKHOLE_BAND if config.music_audio_device else LOW_BAND)
        self.media_metadata = True
        self.capture = None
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
        self.moves = MovePlayer()
        self.pet_engine = None       # walle 模式：拟声引擎（姿态 + 音频）
        self.pet_audio = None        # voice 模式：只出声的拟声引擎
        self.think = ThinkLayer()
        self.mixer = MotionMixer(self._idle, self._talking, self.gaze, self.overlay, self.body,
                                 self.head_limit, self.affect, hz=motion_mixer_hz())
    def transition(self, new_state: State) -> None:
        if new_state is not self.state:
            print(f"[FSM] {self.state.name} → {new_state.name}", flush=True)
        self.state = new_state
    async def motion_loop(self, stop_event: asyncio.Event, vision: FaceTracker | None = None) -> None:
        from brain.motion_loop import run_motion

        await run_motion(self, stop_event, vision)

    def react_gesture(self, gesture: str | None, now: float) -> None:
        """本地 ANE 手势：停=闭嘴打断，挥手=唤醒+示意，竖拇指=正向反馈+点头。"""
        if gesture == "stop" and music.enabled:
            print("[GESTURE] 触发 stop → 退出听歌模式", flush=True)
            music.exit_by_user("手势 stop")
        elif gesture == "stop" and self.state is State.SPEAKING and self._duplex is not None:
            print("[GESTURE] 触发 stop → 打断播报", flush=True)
            self.stop_speaking(self._duplex)
        elif gesture == "wave":
            print("[GESTURE] 触发 wave → 唤醒+示意", flush=True)
            self.affect.on_speech(now); self.overlay.trigger("perk", now)
        elif gesture == "thumbs_up":
            print("[GESTURE] 触发 thumbs_up → 正向反馈+点头", flush=True)
            self.affect.on_tag("agree", now); self.overlay.trigger("nod", now)
    async def listen_loop(self, duplex, vad_listen, vad_speak, stt, stop_event, *, accept_chat=True) -> None:
        from brain.listen import listen

        await listen(self, duplex, vad_listen, vad_speak, stt, stop_event, accept_chat=accept_chat)

    async def respond_loop(self, duplex, llm, tts, stop_event) -> None:
        self._tts = tts  # 供主动问候播放固定短句（不经过 LLM）
        while not stop_event.is_set():
            if not self.voice_output.locked():
                self.transition(State.LISTENING)
            turn, text = await self.transcripts.get()
            await self._generate_and_speak(turn, text, llm, tts, duplex, stop_event)
    async def _generate_and_speak(self, turn, text, llm, tts, duplex, stop_event) -> None:
        from brain.turn import generate_and_speak

        stop_serial = self._speech_stop
        async with self.voice_output:
            if stop_event.is_set() or stop_serial != self._speech_stop:
                return
            if turn is None:
                self.turn_id += 1
                turn = self.turn_id
            if turn != self.turn_id:
                return
            if self.mini is not None and not music.enabled and is_dance_command(text):
                self.transition(State.DANCING); self.interrupt_turn(duplex); self.gaze.reset()
                await self._dance.session(duplex, stop_event); duplex.drain()
            else:
                await generate_and_speak(self, turn, text, llm, tts, duplex, stop_event)

    def _reset_cues(self) -> None:
        self.overlay.reset()
        for detector in self.vads:
            detector.reset()
    def dialogue_event(self, phase: str, **data) -> None:
        if self.dialogue is not None:
            self.dialogue("dialogue", phase=phase, **data)

    def interrupt_turn(self, duplex, *, keep_unspoken: bool = False) -> None:
        if not keep_unspoken:
            self._unspoken.clear()
        self._interrupt.set(); duplex.clear_spk(); self.body.reset(); self._reset_cues()
        self.dialogue_event("interrupted")

    def submit_text(self, text: str, duplex) -> bool:
        if self.state is State.DANCING:
            return False
        if music.configure_voice_chat(text):
            self.dialogue_event("transcript", text=text)
            return True
        self.stop_speaking(duplex)
        self.dialogue_event("transcript", text=text)
        self.affect.on_speech(time.monotonic())
        self.transcripts.put_nowait((self.turn_id, text))
        return True

    def stop_speaking(self, duplex) -> None:
        self._speech_stop += 1
        self.turn_id += 1
        while not self.transcripts.empty():
            self.transcripts.get_nowait()
        self.affect.on_interrupt(time.monotonic())
        self.interrupt_turn(duplex)

    def _on_speech_start(self) -> None:
        now = time.monotonic()
        self.overlay.trigger("speak", now); self.body.nudge(now, 4); self.affect.on_speech(now)
        self._unspoken.clear(); self.transition(State.SPEAKING); self._speech_guard = True

    def _note_spoken(self, seg: str) -> None:
        self._spoken_norm = (self._spoken_norm + norm_text(seg))[-256:]
    def _set_rms(self, value: float) -> None:
        self.current_rms = value
