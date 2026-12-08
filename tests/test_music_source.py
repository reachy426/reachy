"""无损音源：Swift 编译、PCM 流重采样、降级 mic、Deezer 先验、延迟队列。"""
import io
import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import numpy as np

from motion.audio_dsp import AudioDsp
from motion.groove import Groove, fold_bpm
from music.bpm_lookup import clear_cache, lookup
from music.delay import FeatureDelay
from music.tap import StreamConverter, TapCapture, ensure_binary, start_source

ROOT = Path(__file__).resolve().parents[1]


class SwiftCompileTest(unittest.TestCase):
    @unittest.skipUnless(shutil.which("swiftc"), "需要 macOS swiftc")
    def test_audio_tap_compiles(self):
        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp) / "audio_tap"
            proc = subprocess.run([shutil.which("swiftc") or "swiftc", "-O",
                                   str(ROOT / "tools" / "audio_tap.swift"), "-o", str(output)],
                                  capture_output=True, text=True, timeout=300, check=False)
            self.assertEqual(proc.returncode, 0, proc.stderr[-400:])
            self.assertTrue(output.exists() and output.stat().st_size > 0)


class _Dsp:
    def __init__(self):
        self.frames = []

    def feed(self, frame, now):
        self.frames.append(np.asarray(frame, dtype=np.float32))

    def configure(self, band):
        self.band = band

    def bind(self, feed):        # ADTOF 默认引擎会绑定实时 feed
        self.feed = feed


class ConverterTest(unittest.TestCase):
    def test_48k_stereo_to_16k_mono_frames(self):
        dsp = _Dsp()
        converter = StreamConverter(dsp, rate=48000, channels=2)
        ramp = np.linspace(-1, 1, 48000, dtype=np.float32)
        stereo = np.repeat(ramp, 2).astype("<f4")
        for block in range(0, stereo.size, 9600):
            converter.push(stereo[block:block + 9600].tobytes())
        total = sum(frame.size for frame in dsp.frames)
        self.assertAlmostEqual(total, 16000, delta=480)  # 尾部不足一帧会保留
        self.assertTrue(all(frame.size == 480 for frame in dsp.frames[:-1]))

    def test_empty_and_silence_are_safe(self):
        dsp = _Dsp()
        converter = StreamConverter(dsp, rate=44100, channels=2)
        converter.push(b"")
        converter.push(np.zeros(4410, dtype="<f4").tobytes())
        self.assertTrue(all(np.allclose(frame, 0.0) for frame in dsp.frames))

    def test_tap_silence_is_reported_once_and_cleared_on_real_pcm(self):
        converter = StreamConverter(_Dsp(), rate=16000, channels=2)
        zeros = np.zeros(16000 * 2, dtype="<f4").tobytes()
        for _ in range(3):
            self.assertIsNone(converter.push(zeros))
        self.assertEqual(converter.push(zeros), "silent")
        self.assertIsNone(converter.push(zeros))
        pcm = np.full(480 * 2, 0.002, dtype="<f4").tobytes()
        self.assertEqual(converter.push(pcm), "streaming")
        self.assertIsNone(converter.push(pcm))


class DegradeTest(unittest.TestCase):
    def test_console_prefers_bundled_helper(self):
        with mock.patch.dict("music.tap.os.environ", {"REACHY_CONSOLE_AUDIO_TAP": "/usr/bin/true"}), \
                mock.patch("music.tap.subprocess.run") as build:
            self.assertEqual(ensure_binary(), Path("/usr/bin/true"))
        build.assert_not_called()

    def test_missing_swiftc_returns_none_and_mic(self):
        with mock.patch("music.tap.ensure_binary", return_value=None), \
                mock.patch("music.tap.print"):
            self.assertFalse(TapCapture(_Dsp()).start())
            capture, mode = start_source(_Dsp(), "tap", "")
        self.assertIsNone(capture)
        self.assertEqual(mode, "mic")

    def test_ensure_binary_without_swiftc(self):
        with mock.patch("music.tap.BINARY", Path("/nonexistent/audio_tap")), \
                mock.patch("music.tap.shutil.which", return_value=None), \
                mock.patch("music.tap.print"):
            self.assertIsNone(ensure_binary())


class _Response:
    def __init__(self, payload: bytes) -> None:
        self._buffer = io.BytesIO(payload)

    def __enter__(self):
        return self._buffer

    def __exit__(self, exc_type, exc_value, traceback):
        self._buffer.close()
        return False


class DeezerTest(unittest.TestCase):
    def setUp(self):
        clear_cache()

    def test_search_then_track_bpm_and_cache(self):
        calls = []

        def opener(url, timeout=3):
            calls.append(url)
            if "/search" in url:
                return _Response(json.dumps({"data": [{"id": 42}]}).encode())
            return _Response(json.dumps({"bpm": 118.0}).encode())

        self.assertEqual(lookup("Artist", "Song", opener=opener), 118.0)
        self.assertEqual(lookup("artist", "song", opener=opener), 118.0)  # 同曲缓存
        self.assertEqual(len(calls), 2)
        self.assertIn("artist%3A%22Artist%22", calls[0].replace("%20", "+") + calls[0])

    def test_zero_bpm_and_errors_fall_back_to_none(self):
        def zero(url, timeout=3):
            if "/search" in url:
                return _Response(json.dumps({"data": [{"id": 1}]}).encode())
            return _Response(json.dumps({"bpm": 0}).encode())

        self.assertIsNone(lookup("A", "B", opener=zero))

        def boom(url, timeout=3):
            raise TimeoutError("slow")

        self.assertIsNone(lookup("C", "D", opener=boom))
        self.assertIsNone(lookup("C", "D", opener=boom))  # 失败也缓存，不重试

    def test_empty_result(self):
        def empty(url, timeout=3):
            return _Response(json.dumps({"data": []}).encode())

        self.assertIsNone(lookup("X", "Y", opener=empty))


class PriorTest(unittest.TestCase):
    def test_fold_into_65_160(self):
        self.assertEqual(fold_bpm(118), 118)
        self.assertEqual(fold_bpm(59), 118)
        self.assertEqual(fold_bpm(236), 118)
        self.assertEqual(fold_bpm(30), 120)
        self.assertEqual(fold_bpm(400), 100)
        self.assertIsNone(fold_bpm(0))
        self.assertIsNone(fold_bpm(None))

    def test_prior_lock_ignores_distractors(self):
        dsp, groove = AudioDsp(engine="legacy"), Groove()
        t = 0.0
        with mock.patch("builtins.print"):
            while t < 12.0:
                kick = (t % 0.5) < 0.04          # 真实 120 BPM
                noise = (t % 1.05) < 0.03        # 干扰脉冲（≈57 BPM）
                tt = np.arange(480) / 16000
                frame = (0.6 * np.sin(2 * np.pi * 80 * tt) if kick else 0.05 * np.sin(2 * np.pi * 300 * tt))
                if noise:
                    frame = frame + 0.5 * np.sin(2 * np.pi * 90 * tt)
                groove.update(dsp.feed(frame.astype(np.float32), t), t, voice=False,
                              allowed=True, prior_bpm=118.0)
                t += 0.03
        self.assertTrue(groove.locked)
        self.assertEqual(groove.bpm, 118.0)
        self.assertTrue(groove.prior_bpm == 118.0)

    def test_track_change_clears_prior(self):
        groove = Groove()
        groove.prior_bpm, groove.locked, groove.bpm = 118.0, True, 118.0
        dsp = AudioDsp(engine="legacy")
        with mock.patch("builtins.print"):
            groove.update(dsp.feed(np.zeros(480, dtype=np.float32), 0.0), 0.0,
                          voice=False, allowed=True, prior_bpm=None)
        self.assertIsNone(groove.prior_bpm)
        self.assertFalse(groove.locked)


class DelayTest(unittest.TestCase):
    def test_zero_delay_is_passthrough(self):
        from motion.audio_dsp import Features

        delay = FeatureDelay(0)
        feature = Features(7, 0.1, 0.2, 1.0, False)
        self.assertIs(delay.feed(feature, 5.0), feature)

    def test_ring_delay_matches_milliseconds(self):
        from motion.audio_dsp import Features

        delay = FeatureDelay(200)
        seqs = []
        for index, now in enumerate((0.0, 0.1, 0.2, 0.3, 0.4)):
            feature = Features(index, 0.1, 0.2, 1.0, False)
            seqs.append((now, delay.feed(feature, now).seq))
        self.assertEqual(seqs, [(0.0, 0), (0.1, 0), (0.2, 0), (0.3, 1), (0.4, 2)])


if __name__ == "__main__":
    unittest.main()
