"""双模式接线：CLI/环境变量、FX 挂到 spk、宠物模式防自激。"""
from __future__ import annotations

import asyncio
import os
import queue
import threading
import unittest
from types import SimpleNamespace
from unittest import mock

import numpy as np

import main as entry
from brain import walle_mode
from robot.audio import DuplexAudio
from walle_pet import WallePetEngine


class ArgsTest(unittest.TestCase):
    def test_defaults_are_voice_and_eve_cute(self):
        with mock.patch.dict(os.environ, {}, clear=False):
            args = entry._parse_args([])
        self.assertEqual(args.mode, "voice")
        self.assertEqual(args.fx, "eve_cute")
        self.assertEqual(args.fx_params, "fx_params.json")

    def test_env_overrides_then_cli_wins(self):
        env = {"REACHY_MODE": "walle", "REACHY_FX": "walle_metal"}
        with mock.patch.dict(os.environ, env):
            self.assertEqual(entry._parse_args([]).mode, "walle")
            args = entry._parse_args(["--mode", "voice", "--fx", "tiny_spk"])
        self.assertEqual((args.mode, args.fx), ("voice", "tiny_spk"))

    def test_invalid_mode_is_rejected(self):
        with self.assertRaises(SystemExit):
            entry._parse_args(["--mode", "dance"])


class SpeakerFxTest(unittest.TestCase):
    def _duplex(self) -> DuplexAudio:
        duplex = object.__new__(DuplexAudio)       # 只测播放侧的 fx 钩子
        duplex._spk = queue.Queue(maxsize=4)
        duplex._partial = np.zeros(0, dtype=np.float32)
        duplex._lock = threading.Lock()
        duplex.fx = None
        return duplex

    def test_fx_transforms_pcm_before_queue(self):
        duplex = self._duplex()
        duplex.fx = SimpleNamespace(process=lambda x: x * 0.5)
        asyncio.run(duplex.write_marked(np.ones(1600, dtype=np.float32), None))
        queued, marker = duplex._spk.get_nowait()
        self.assertIsNone(marker)
        self.assertAlmostEqual(float(queued[0]), 0.5)

    def test_no_fx_keeps_pcm_untouched(self):
        duplex = self._duplex()
        asyncio.run(duplex.write_marked(np.ones(1600, dtype=np.float32) * 0.3, None))
        queued, _marker = duplex._spk.get_nowait()
        self.assertAlmostEqual(float(queued[0]), 0.3)


class _FakeDuplex:
    def __init__(self, frames, playing=False):
        self.frames = list(frames)
        self.is_playing = playing
        self.written = []

    async def read(self, timeout=None):
        await asyncio.sleep(0)
        return self.frames.pop(0) if self.frames else np.zeros(480, dtype=np.float32)

    async def write(self, chunk):
        self.written.append(chunk)


class _FakeVision:
    def __init__(self, kind):
        self.kind = kind

    def latest_kind(self):
        return self.kind


def _loud(n=480):
    return (0.4 * np.random.default_rng(1).standard_normal(n)).astype(np.float32)


def _fsm():
    return SimpleNamespace(dsp=mock.MagicMock(), capture=None, vads=(), state=None,
                           affect=SimpleNamespace(on_speech=lambda now: None),
                           _duplex=None)


class WalleGuardTest(unittest.TestCase):
    def _run(self, *, frames, playing, kind="") -> WallePetEngine:
        engine = WallePetEngine()
        fsm = _fsm()
        stop = asyncio.Event()
        duplex = _FakeDuplex(frames, playing=playing)
        original_read = duplex.read

        async def read(timeout=None):
            if not duplex.frames:
                stop.set()
            return await original_read(timeout)

        duplex.read = read
        with mock.patch.object(walle_mode, "start_source", return_value=(None, "mic")), \
                mock.patch.object(walle_mode, "VAD",
                                  return_value=SimpleNamespace(is_speech=lambda f: True,
                                                               reset=lambda: None)):
            asyncio.run(walle_mode.run_walle(fsm, duplex, stop, _FakeVision(kind), engine))
        return engine

    def test_loud_sound_triggers_surprised_when_idle(self):
        engine = self._run(frames=[_loud() for _ in range(6)], playing=False)
        self.assertEqual(len(engine.drain()), 1)

    def test_playback_suppresses_self_trigger(self):
        engine = self._run(frames=[_loud() for _ in range(12)], playing=True)
        self.assertEqual(len(engine.drain()), 0)      # 播放期一声都不发

    def test_cat_triggers_love_cat_once(self):
        engine = self._run(frames=[np.zeros(480, dtype=np.float32) for _ in range(8)],
                           playing=False, kind="cat")
        self.assertEqual(len(engine.drain()), 1)

    def test_face_edge_triggers_greet(self):
        engine = self._run(frames=[np.zeros(480, dtype=np.float32) for _ in range(8)],
                           playing=False, kind="face")
        self.assertEqual(len(engine.drain()), 1)


if __name__ == "__main__":
    unittest.main()
