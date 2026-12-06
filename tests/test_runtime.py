import asyncio
import math
import os
import subprocess
import sys
import unittest
from unittest.mock import AsyncMock, Mock, patch

import numpy as np
from reachy_mini.utils import create_head_pose
from test_sim import FakeDuplex, FakeLLM, FakeMini, FakeSTT, FakeTTS, FakeVAD

import main
from brain.llm import SYSTEM_PROMPT
from brain.runtime import MAX_UTTERANCE_FRAMES, State
from brain.speak import THINK_DELAY
from config import config
from motion.talking import HeadLimiter


class _FrameDuplex:
    is_playing = False

    def __init__(self, frames):
        self.frames = list(frames)

    async def read(self, timeout=None):
        await asyncio.sleep(0)
        return self.frames.pop(0) if self.frames else None

    def clear_spk(self):
        pass

    def drain(self):
        pass


class _HeadVAD:
    """前 5 帧有人声（凑够 START_FRAMES），之后静音。"""

    def __init__(self):
        self.seen = 0

    def reset(self):
        pass

    def is_speech(self, frame):
        self.seen += 1
        return self.seen <= 5


class _TextSTT:
    def __init__(self, text):
        self.text = text

    async def transcribe(self, audio):
        return self.text


class RuntimeTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.enterContext(patch("brain.runtime.append_turn"))

    async def test_default_factory_warms_and_closes(self):
        stop = asyncio.Event()
        llm = Mock(warmup=AsyncMock(), close=AsyncMock())
        llm.warmup.side_effect = stop.set
        with patch("main.make_chat", return_value=llm) as factory, patch("main.FaceTracker", return_value=None):
            await main._run(FakeMini(), stop, duplex=FakeDuplex(), vad_listen=FakeVAD(),
                            vad_speak=FakeVAD(), stt=FakeSTT(), tts=FakeTTS())
        factory.assert_called_once()
        llm.warmup.assert_awaited_once()
        llm.close.assert_awaited_once()

    async def test_thinking_visible_reset_then_pcm_tag_and_turn_trace(self):
        fsm = main.ReachyFSM(FakeMini())
        fsm.turn_id = 1
        fsm.vads = (FakeVAD(), FakeVAD())
        trace = Mock()
        thinking = asyncio.Event()

        def trigger(action, _):
            trace(action)
            if action == "thinking":
                thinking.set()

        def reset():
            trace("reset")

        async def segments(_, visible, *, on_search=None):
            await asyncio.wait_for(thinking.wait(), 1)
            visible()
            self.assertEqual([vad.reset_count for vad in fsm.vads], [1, 1])
            yield "[nod]这是已经生成的回复。"

        llm = Mock(engine="cloud", speech_segments=segments)
        self.assertEqual(THINK_DELAY, 0.45)
        with patch("brain.speak.THINK_DELAY", 0.001), patch.object(fsm.overlay, "trigger", trigger), \
                patch.object(fsm.overlay, "reset", reset), patch("brain.runtime.print") as output:
            await fsm._generate_and_speak(1, "原文\n续句", llm, FakeTTS(n=2), FakeDuplex(), asyncio.Event())
        self.assertEqual([c.args[0] for c in trace.call_args_list], ["thinking", "reset", "speak", "nod"])
        logs = [call.args[0] for call in output.call_args_list if call.args[0].startswith("[TURN]")]
        self.assertEqual(logs, ["[TURN] engine=cloud stt=原文 续句 reply=这是已经生成的回复。"])

    async def test_interruption_stop_and_cancellation_clear_all_cues(self):
        for mode in ("barge", "stop", "cancel"):
            with self.subTest(mode=mode):
                started, stop, closed = asyncio.Event(), asyncio.Event(), asyncio.Event()
                fsm = main.ReachyFSM(FakeMini())
                fsm.turn_id = 1
                fsm.vads = (FakeVAD(), FakeVAD())
                duplex = FakeDuplex()

                async def stalled(_, started=started, closed=closed):
                    started.set()
                    try:
                        await asyncio.Future()
                        yield "不可达"
                    finally:
                        closed.set()

                llm = Mock(spec=FakeLLM)
                llm.stream_sentences = stalled
                with patch.object(fsm.overlay, "reset") as reset, patch.object(duplex, "clear_spk") as clear:
                    with patch("brain.speak.THINK_DELAY", 0.05), patch.object(fsm.overlay, "trigger") as trigger:
                        task = asyncio.create_task(fsm._generate_and_speak(1, "问", llm, FakeTTS(), duplex, stop))
                        await asyncio.wait_for(started.wait(), 1)
                        if mode == "barge":
                            fsm.interrupt_turn(duplex)
                        elif mode == "stop":
                            stop.set()
                        else:
                            task.cancel()
                        await asyncio.gather(task, return_exceptions=(mode == "cancel"))
                        await asyncio.sleep(0.06)
                    trigger.assert_not_called()
                    reset.assert_called_once()
                    clear.assert_called_once()
                    self.assertEqual([vad.reset_count for vad in fsm.vads], [1, 1])
                    self.assertTrue(closed.is_set())

    async def test_final_target_limits_after_gaze_and_overlay(self):
        stop = asyncio.Event()
        mini = Mock(spec=FakeMini)
        fsm = main.ReachyFSM(mini)
        fsm.state = State.SPEAKING
        draws = []

        def capture(*, head, **_):
            draws.append(head)
            if len(draws) >= 3:
                stop.set()

        mini.set_target.side_effect = capture
        full = create_head_pose(yaw=40, pitch=30)
        with patch.object(fsm.gaze, "apply", return_value=full), patch.object(
            fsm.overlay, "update", return_value=(0.15, 0.10, 1.5),
        ):
            await asyncio.wait_for(fsm.motion_loop(stop, Mock()), 1)
        self.assertTrue(all(0 <= math.degrees(math.atan2(head[1, 0], head[0, 0])) <= 6 for head in draws))
        limiter = HeadLimiter()
        last = (0.0, 0.0)
        full[0, 3] = 0.01
        for _ in range(30):
            safe = limiter.apply(full, 0.04)
            angles = tuple(map(math.degrees, (limiter.yaw, limiter.pitch)))
            self.assertLessEqual(math.dist(last, angles), 12 * 0.04 + 1e-10)
            last = angles
            np.testing.assert_array_equal(safe[:3, 3], full[:3, 3])
        self.assertAlmostEqual(last[0], 6)
        self.assertAlmostEqual(last[1], 4)

    async def test_failed_turn_drops_unspoken_but_preempt_keeps_it(self):
        fsm = main.ReachyFSM(FakeMini())
        fsm.turn_id = 1
        fsm._unspoken.append("你好 小瑞", 1.0)

        async def boom(text, visible, *, on_search=None):
            raise TimeoutError("cloud")
            yield "不可达"

        await fsm._generate_and_speak(1, "你好 小瑞", Mock(speech_segments=boom, engine="local"),
                                      FakeTTS(), FakeDuplex(), asyncio.Event())
        self.assertEqual(fsm._unspoken.append("你好小瑞", 1.1), "你好小瑞")

        async def preempt(text, visible, *, on_search=None):
            fsm.turn_id = 3
            fsm._interrupt.set()
            if False:
                yield "不会播"

        fsm._unspoken.clear()
        fsm.turn_id = 2
        fsm._unspoken.append("前半", 2.0)
        await fsm._generate_and_speak(2, "前半", Mock(speech_segments=preempt, engine="local"),
                                      FakeTTS(), FakeDuplex(), asyncio.Event())
        self.assertEqual(fsm._unspoken.append("后半", 2.1), "前半 后半")

    async def test_noise_keeps_dozing_but_valid_text_wakes(self):
        from motion.affect import Affect

        for text, should_wake in (("", False), ("你好", True)):
            with self.subTest(text=text or "空转写"):
                fsm = main.ReachyFSM(FakeMini())
                fsm.affect = Affect(doze_after=60)
                fsm.affect.update(120)
                self.assertTrue(fsm.affect.dozing)
                frames = [np.full(480, 0.05, dtype=np.float32)] * 30
                stop = asyncio.Event()
                task = asyncio.create_task(fsm.listen_loop(
                    _FrameDuplex(frames), _HeadVAD(), _HeadVAD(), _TextSTT(text), stop))
                await asyncio.sleep(0.05)
                stop.set()
                await asyncio.wait_for(task, 2)
                self.assertEqual(fsm.affect.dozing, not should_wake)
                self.assertEqual(fsm.transcripts.qsize(), 1 if should_wake else 0)

    def test_speech_cap_defaults_to_fifteen_seconds_and_env_overrides(self):
        self.assertEqual(config.vad_max_speech_sec, 15.0)
        self.assertEqual(config.vad_min_rms, 0.0)  # 默认不过滤，可用 VAD_MIN_RMS 抬门限
        self.assertEqual(MAX_UTTERANCE_FRAMES, int(15.0 / 0.03))
        env = dict(os.environ, VAD_MAX_SPEECH_SEC="7")
        out = subprocess.run([sys.executable, "-c",
                              "from brain.runtime import MAX_UTTERANCE_FRAMES as f; print(f)"],
                             env=env, capture_output=True, text=True, check=True, timeout=30)
        self.assertEqual(int(out.stdout.strip()), int(7 / 0.03))

    def test_static_prompt_matches_language_and_avoids_dialect(self):
        for phrase in ("纯中文问就用纯中文答", "纯英文问就用纯英文答", "专有名词", "咋、啥、整、唠"):
            self.assertIn(phrase, SYSTEM_PROMPT)
        self.assertTrue(SYSTEM_PROMPT.endswith("/no_think"))
