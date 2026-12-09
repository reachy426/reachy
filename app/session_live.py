"""Full-duplex Live audio; cloud subtitles drive barge-in, local buffers stop immediately."""

from __future__ import annotations

import asyncio
from contextlib import suppress

import numpy as np

from app.finish_task import finish
from app.live_settings import live_options, network_offline, require_online_live
from brain.hallucination import is_echo, norm_text
from brain.live import LiveConfig, LiveError, LiveResampler, LiveSession, event_audio
from brain.music import music
from brain.runtime import State
from robot.audio import rms


async def start_live(session, fsm, duplex) -> None:
    options = live_options()
    live = LiveSession(LiveConfig(options.api_key, host=options.host, voice=options.voice,
                                  instructions=options.instructions))
    loop = asyncio.get_running_loop()
    ready: asyncio.Future[None] = loop.create_future()
    deadline = loop.time() + options.minutes * 60
    session._emit("stage", stage="live_connecting")
    task = asyncio.create_task(LiveDialogue(session, fsm, duplex, live).run(deadline, ready))
    session._tasks.append(task)
    try:
        await ready
    except asyncio.CancelledError:
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
        raise

def _safe_error(label: str, exc: Exception, key: str) -> str:
    detail = " ".join(str(exc).replace(key, "[REDACTED]").split())[:240]
    return f"{label}：{detail or type(exc).__name__}"

class LiveDialogue:
    def __init__(self, session, fsm, duplex, live: LiveSession) -> None:
        self.session, self.fsm, self.duplex, self.live = session, fsm, duplex, live
        self.audio: asyncio.Queue[np.ndarray] = asyncio.Queue(maxsize=48)
        self.writing: asyncio.Task | None = None
        self.resample = LiveResampler()
        self.caption = {"user": "", "robot": ""}
        self.cutoff, self.last_audio, self.play_from = -1.0, 0.0, None

    def _clear_audio(self) -> None:
        if self.writing is not None:
            self.writing.cancel()
        while not self.audio.empty():
            self.audio.get_nowait()
        self.resample = LiveResampler()
        self.duplex.clear_spk()
        self.play_from = None
        if self.fsm.state is State.SPEAKING:
            self.fsm.transition(State.LISTENING)
        self.fsm._speech_guard = False

    def _publish(self, role: str) -> None:
        if text := self.caption[role].strip():
            self.session._emit("transcript", role=role, text=text)
            if self.session.bus is None:
                print(f"[LIVE] {role}: {' '.join(text.splitlines())}", flush=True)
        self.caption[role] = ""

    async def run(self, deadline: float, ready: asyncio.Future[None]) -> None:
        tasks: list[asyncio.Task] = []
        limit = asyncio.timeout_at(deadline)
        try:
            async with limit:
                require_online_live()
                if self.session._stop.is_set():
                    raise asyncio.CancelledError
                await self.live.open()
                self.duplex.drain()  # Do not upload frames collected during the handshake.
                self.fsm._interrupt.clear()
                self.fsm._spoken_norm = ""
                self.fsm.transition(State.LISTENING)
                self.fsm.dialogue_event("listening")
                ready.set_result(None)
                tasks = [asyncio.create_task(loop()) for loop in (self._up, self._down, self._play)]
                done, _ = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
                for task in done:
                    task.result()
                raise LiveError("服务端已断开")
        except asyncio.CancelledError:
            ready.cancel()
            raise
        except TimeoutError:
            message = ("达到千问 Live 连接时间上限；请手动重新启动互动" if limit.expired()
                       else "千问 Live 连接或握手超时；请检查地域和网络")
            error = LiveError(message)
        except Exception as exc:  # noqa: BLE001 — sanitize provider failures before reporting them
            label = "千问 Live 已停止" if ready.done() else "千问 Live 连接失败"
            error = LiveError(_safe_error(label, exc, self.live.config.api_key))
        finally:
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
            try:
                self._clear_audio()
                self._publish("user")
                self._publish("robot")
            finally:
                with suppress(Exception):  # Socket close is best effort; do not replace the original failure.
                    await finish(self.live.close())
        if not ready.done():
            ready.set_exception(error)
        elif not ready.cancelled():
            raise error from None

    async def _up(self) -> None:
        clock = asyncio.get_running_loop().time
        while True:
            if (frame := await self.duplex.read(timeout=0.3)) is None:
                continue
            self.fsm.mic_rms = rms(frame)
            if self.fsm.capture is None:
                self.fsm.dsp.feed(frame, clock())
            if music.enabled or self.session._stop.is_set() or network_offline():
                continue
            await self.live.send_audio(np.clip(frame * 32768, -32768, 32767).astype("<i2").tobytes())

    async def _down(self) -> None:
        async for event in self.live.events():
            kind = event["type"]
            if kind == "session.input_transcript.delta":
                self._heard(event)
            elif kind in ("session.output_audio.delta", "session.output_transcript.delta"):
                if self.fsm._interrupt.is_set() or event.get("start_ms", 0) < self.cutoff:
                    continue
                self._publish("user")
                if kind == "session.output_transcript.delta":
                    text = event["delta"]
                    self.fsm._note_spoken(text)
                    self.caption["robot"] = (self.caption["robot"] + text)[-4096:]
                    if self.fsm.state is State.SPEAKING:
                        self.fsm.dialogue_event("caption", text=self.caption["robot"])
                elif pcm := event_audio(event):
                    self.last_audio = asyncio.get_running_loop().time()
                    if self.play_from is None:
                        self.play_from = event.get("start_ms", 0)
                    samples = np.frombuffer(self.resample.feed(pcm), dtype="<i2").astype(np.float32) / 32768
                    if samples.size:
                        try:
                            self.audio.put_nowait(samples)
                        except asyncio.QueueFull:
                            raise LiveError("播放缓冲已满") from None
            elif kind == "session.closed":
                return

    def _heard(self, event: dict) -> None:
        text = event["delta"]
        recent_audio = self.play_from is not None or asyncio.get_running_loop().time() - self.last_audio < 0.7
        if not norm_text(text) or (recent_audio and is_echo(text, self.fsm._spoken_norm, approximate=True)):
            return  # Text guard only; speaker-to-mic echo cancellation is not assured.
        end = event.get("end_ms", 0)
        interrupted = self.play_from is not None and end >= self.play_from
        if interrupted:
            self.fsm.interrupt_turn(self.duplex)
            self._clear_audio()
            self.cutoff = max(self.cutoff, end)
        self.fsm._interrupt.clear()
        self._publish("robot")
        self.caption["user"] = (self.caption["user"] + text)[-4096:]
        self.fsm.dialogue_event("transcript", text=self.caption["user"], level=self.fsm.mic_rms)
        self.fsm.affect.on_speech(asyncio.get_running_loop().time())

    async def _play(self) -> None:
        clock = asyncio.get_running_loop().time
        task = asyncio.current_task()
        assert task is not None
        while True:
            if self.fsm._interrupt.is_set() and self.play_from is not None:
                self._clear_audio()
            try:
                chunk = await asyncio.wait_for(self.audio.get(), timeout=0.2)
            except TimeoutError:
                if self.play_from is not None and not self.duplex.is_playing and clock() - self.last_audio > 0.4:
                    self._publish("robot")
                    self._clear_audio()
                    self.fsm.dialogue_event("ready")
                continue
            if self.fsm._interrupt.is_set() or self.play_from is None:
                continue
            level = rms(chunk)
            if self.fsm.state is not State.SPEAKING and level > 1e-4:
                self.fsm._on_speech_start()
                self.fsm.dialogue_event("speaking", text=self.caption["robot"], level=level)
            self.fsm._set_rms(level)
            self.fsm.dialogue_event("output", level=level)
            self.writing = asyncio.create_task(self.duplex.write(chunk))
            # Cancelling a queued write is a barge-in, not a cancellation of the player.
            with suppress(asyncio.CancelledError):
                await self.writing
            if task.cancelling():
                raise asyncio.CancelledError
            self.writing = None
