"""Reachy dialogue FSM: turn cancellation, playback and bounded motion."""
import asyncio
import time
from enum import Enum, auto

import numpy as np

from brain.hallucination import is_echo, norm_text
from brain.music import music
from brain.music_intent import handle as handle_music
from brain.unspoken import Unspoken
from config import config
from motion.affect import Affect
from motion.dance import DanceAnimation, is_dance_command
from motion.dsp_factory import BLACKHOLE_BAND, LOW_BAND, make_dsp
from motion.gaze import GazeController
from motion.idle import IdleAnimation
from motion.mixer import MotionMixer
from motion.player import MovePlayer, catalog_tag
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
        self.state = State.IDLE
        self.current_rms = 0.0
        self.turn_id = 0
        self.dialogue = None
        self._speech_guard = False
        self._guard_until = 0.0
        self._spoken_norm = ""
        self._unspoken = Unspoken()
        self.transcripts: asyncio.Queue[tuple[int, str]] = asyncio.Queue()
        self._duplex = None
        self.dsp = make_dsp(BLACKHOLE_BAND if config.music_audio_device else LOW_BAND)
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
                                 self.head_limit, self.affect, hz=config.mixer_hz)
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
            self.interrupt_turn(self._duplex)
        elif gesture == "wave":
            print("[GESTURE] 触发 wave → 唤醒+示意", flush=True)
            self.affect.on_speech(now); self.overlay.trigger("perk", now)
        elif gesture == "thumbs_up":
            print("[GESTURE] 触发 thumbs_up → 正向反馈+点头", flush=True)
            self.affect.on_tag("agree", now); self.overlay.trigger("nod", now)
    async def listen_loop(self, duplex, vad_listen, vad_speak, stt, stop_event) -> None:
        self.vads, self._duplex = (vad_listen, vad_speak), duplex
        prev_vad = None
        while not stop_event.is_set():
            if self.state is State.DANCING:
                prev_vad = None
                await asyncio.sleep(0.1)
                continue
            frames, preroll, started, run, silent, turn = [], [], False, 0, 0, self.turn_id
            next_meter = 0.0
            while not stop_event.is_set() and self.state is not State.DANCING:
                frame = await duplex.read(timeout=0.5)
                if frame is None:
                    continue
                self.mic_rms = float(np.sqrt(np.mean(np.square(frame))))
                if self.capture is None:
                    self.dsp.feed(frame, time.monotonic())
                preroll = (preroll + [frame])[-(PRE_ROLL_FRAMES + SPEAK_START_FRAMES):]
                guard = not started and (self._speech_guard or time.monotonic() < self._guard_until or duplex.is_playing)
                if guard:
                    self._voice_until = time.monotonic() + 0.5  # 播报本身也算人声
                vad, need = (vad_speak, SPEAK_START_FRAMES) if guard else (vad_listen, START_FRAMES)
                if vad is not prev_vad:
                    vad.reset(); prev_vad, run = vad, 0
                if not started:
                    loud = self.mic_rms >= config.vad_min_rms
                    run = run + 1 if vad.is_speech(frame) and loud else 0
                    if run >= need:
                        started = True
                        self.turn_id = turn = self.turn_id + 1
                        self.interrupt_turn(duplex, keep_unspoken=not guard and self.state is not State.SPEAKING)
                        prev_vad = vad_listen
                        frames = preroll if guard else preroll[-PRE_ROLL_FRAMES:]
                        now = time.monotonic()
                        self.dialogue_event("listening", level=self.mic_rms)
                        self.overlay.trigger("heard", now); self.body.nudge(now, 2)
                        if guard:  # 仅真实打断播报才算交互；空闲杂音不重置打盹计时
                            self.affect.on_interrupt(now)
                        print(f"[VAD] {'打断' if guard else '开口'}，turn={turn}，开始录音", flush=True)
                    continue
                frames.append(frame)
                if self.dialogue is not None and (now := time.monotonic()) >= next_meter:
                    next_meter = now + 0.09
                    self.dialogue_event("input", level=self.mic_rms)
                silent = 0 if vad_listen.is_speech(frame) else silent + 1
                if silent >= config.vad_silence_frames or len(frames) >= MAX_UTTERANCE_FRAMES:
                    break
            if stop_event.is_set() or not started or not frames:
                continue
            self.dialogue_event("recognizing")
            text = (await stt.transcribe(np.concatenate(frames)) or "").strip()
            self.dialogue_event("ready")
            if len(text) >= 2 and turn == self.turn_id:  # 过滤单字碎片
                if is_echo(text, self._spoken_norm):
                    print(f"[STT] 丢弃回声文本：{text}", flush=True)
                else:
                    print(f"[STT] 转写：{text}", flush=True)
                    self.dialogue_event("transcript", text=text)
                    if not music.enabled:
                        heard = catalog_tag(text)
                        if heard:
                            self.moves.request(*heard)
                        else:
                            self.moves.request_heard(getattr(stt, "last_emotion", None))
                    if not music.enabled and music.enter_phrase(text):  # 本地直通兜底
                        print("[MUSIC] 本地直通：进入听歌模式", flush=True); music.enter(); continue
                    if handle_music(self, text):
                        continue
                    self.affect.on_speech(time.monotonic())  # 仅有效文本唤醒/重置打盹
                    self.transcripts.put_nowait((turn, self._unspoken.append(text, time.monotonic())))
    async def respond_loop(self, duplex, llm, tts, stop_event) -> None:
        self._tts = tts  # 供主动问候播放固定短句（不经过 LLM）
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
        from brain.turn import generate_and_speak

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

    def _on_speech_start(self) -> None:
        now = time.monotonic()
        self.overlay.trigger("speak", now); self.body.nudge(now, 4); self.affect.on_speech(now)
        self._unspoken.clear(); self.transition(State.SPEAKING); self._speech_guard = True

    def _note_spoken(self, seg: str) -> None:
        self._spoken_norm = (self._spoken_norm + norm_text(seg))[-256:]
    def _set_rms(self, value: float) -> None:
        self.current_rms = value
