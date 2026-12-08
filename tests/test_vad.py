import asyncio
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

import numpy as np

from brain.vad import MODEL_URL, VAD, _load_session, calibrate
from main import ReachyFSM
from robot.audio import FRAME_SAMPLES


def speech_frame():
    t = np.arange(FRAME_SAMPLES, dtype=np.float32) / 16000
    return 0.03 * (np.sin(2 * np.pi * 180 * t) + np.sin(2 * np.pi * 360 * t))


class FakeSession:
    def __init__(self):
        self.feeds = []

    def run(self, _, feeds):
        self.feeds.append({name: value.copy() for name, value in feeds.items()})
        voiced = bool(feeds["input"].any())
        state = feeds["state"] * 0.5 + float(voiced)
        return np.array([[0.95 if voiced or state.any() else 0.01]]), state


class VadTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.session = FakeSession()
        self.enterContext(patch("brain.vad._load_session", return_value=self.session))

    def test_480_hop_512_window_plus_context(self):
        vad = VAD()
        speech = speech_frame()
        self.assertTrue(vad.is_speech(speech))
        self.assertTrue(vad.is_speech(speech * 2))
        first, second = self.session.feeds
        self.assertEqual(first["input"].shape, (1, 576))
        self.assertEqual(first["sr"].dtype, np.int64)
        self.assertEqual(first["sr"].item(), 16000)
        np.testing.assert_array_equal(first["input"][0, :96], 0)
        np.testing.assert_array_equal(second["input"][0, :96], speech[-96:])
        np.testing.assert_array_equal(second["input"][0, 96:], speech * 2)
        with self.assertRaisesRegex(ValueError, "480 mono samples"):
            vad.is_speech(np.zeros(512))

    def test_silence_high_gate_state_decay_and_reset(self):
        listen, playback = VAD(), VAD(energy_threshold=0.048)
        silence, speech = np.zeros(FRAME_SAMPLES), speech_frame()
        self.assertFalse(listen.is_speech(silence))
        self.assertFalse(playback.is_speech(speech))
        self.assertTrue(listen.is_speech(speech))
        self.assertFalse(listen.is_speech(silence))
        self.assertFalse(listen.is_speech(silence))
        quiet1, quiet2 = self.session.feeds[-2:]
        np.testing.assert_array_equal(quiet1["input"], 0)
        np.testing.assert_array_equal(quiet1["state"], 1)
        np.testing.assert_array_equal(quiet2["state"], 0.5)
        listen.reset()
        self.assertTrue(listen.is_speech(speech))
        np.testing.assert_array_equal(self.session.feeds[-1]["state"], 0)
        np.testing.assert_array_equal(self.session.feeds[-1]["input"][0, :96], 0)

    def test_missing_model_has_download_url(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = str(Path(tmp) / "missing.onnx")
            with self.assertRaises(FileNotFoundError) as ctx:
                _load_session(Path(path))
        self.assertIn(MODEL_URL, str(ctx.exception))
        self.assertIn(path, str(ctx.exception))

    async def test_calibrate_retains_floor(self):
        mic = SimpleNamespace(read=AsyncMock(return_value=np.zeros(FRAME_SAMPLES)))
        with patch("brain.vad.time", SimpleNamespace(monotonic=Mock(side_effect=(0, 0.1, 0.6)))):
            vad = await calibrate(mic)
        self.assertEqual(vad.energy_threshold, 0.002)
        mic.read.assert_awaited_once_with(timeout=0.05)

    async def test_barge_in_keeps_quiet_onset_and_confirmation_with_570ms_tail(self):
        fsm, stop = ReachyFSM(None), asyncio.Event()
        speak, listen = VAD(energy_threshold=0.048), VAD()
        with patch.object(speak, "reset", wraps=speak.reset) as speak_reset, \
                patch.object(listen, "reset", wraps=listen.reset) as listen_reset:
            voice = speech_frame() * 3
            silence = np.zeros(FRAME_SAMPLES)
            onset = speech_frame()  # Below playback energy gate, but still part of the utterance.
            prefix = [silence] * 5 + [onset] * 2 + [voice] * 12
            continuation = [silence] * 12 + [voice] * 4 + [silence] * 19
            frames = prefix + continuation

            async def read(timeout):
                if frames:
                    return frames.pop(0)
                stop.set()
                return None

            duplex = SimpleNamespace(read=read, is_playing=True, clear_spk=Mock())

            async def transcribe(audio):
                duplex.clear_spk.assert_not_called()
                self.assertFalse(frames)
                np.testing.assert_array_equal(audio, np.concatenate(prefix + continuation))
                return "hello"

            stt = SimpleNamespace(transcribe=AsyncMock(side_effect=transcribe))
            await fsm.listen_loop(duplex, listen, speak, stt, stop)
        duplex.clear_spk.assert_called_once()
        self.assertEqual(speak_reset.call_count, 2)
        self.assertEqual(listen_reset.call_count, 2)
        stt.transcribe.assert_awaited_once()
        self.assertEqual(fsm.transcripts.get_nowait(), (1, "hello"))

    async def test_unspoken_continuation_caps_at_three_and_clears_on_speech(self):
        fsm, stop = ReachyFSM(None), asyncio.Event()
        silence, voice = np.zeros(FRAME_SAMPLES), speech_frame() * 3
        frames = ([voice] * 12 + [silence] * 19) * 5
        words = ["I'm trying", "to find", "the setting", "for this app", "new question"]
        clock = Mock(return_value=1.0)

        async def read(timeout):
            if len(frames) == 31:
                fsm._on_speech_start()
            if frames:
                return frames.pop(0)
            stop.set()
            return None

        duplex = SimpleNamespace(read=read, is_playing=False, clear_spk=Mock())
        stt = SimpleNamespace(transcribe=AsyncMock(side_effect=words))
        with patch("brain.runtime.time", SimpleNamespace(monotonic=clock)):
            await fsm.listen_loop(duplex, VAD(), VAD(energy_threshold=0.048), stt, stop)
        self.assertEqual([fsm.transcripts.get_nowait() for _ in words], [
            (1, "I'm trying"), (2, "I'm trying to find"), (3, "I'm trying to find the setting"),
            (4, "to find the setting for this app"), (5, "new question"),
        ])
        fsm.interrupt_turn(duplex)
        self.assertEqual(fsm._unspoken.append("fresh after explicit interruption", 1.0), "fresh after explicit interruption")

    def test_unspoken_expires_each_fragment_after_eight_seconds(self):
        buffer = ReachyFSM(None)._unspoken
        self.assertEqual(buffer.append("一段", 1), "一段")
        self.assertEqual(buffer.append("二段", 9), "一段 二段")
        self.assertEqual(buffer.append("三段", 9.01), "二段 三段")
