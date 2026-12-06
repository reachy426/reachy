"""本地手势：几何判定、去抖/冷却、抓拍编码、FSM 反应（不连相机）。"""
import contextlib
import io
import threading
import unittest
from dataclasses import replace
from unittest.mock import Mock, patch

from PIL import Image
from test_sim import FakeDuplex, FakeMini

import main
from brain.runtime import State
from config import config
from motion.affect import Affect
from robot.eyes import STOP, THUMBS_UP, WAVE, Eyes, GestureGate, hand_shape
from robot.frame import encode_jpeg


def _palm(open_palm: bool = True) -> dict:
    points = {"wrist": (0.5, 0.2), "thumbtip": (0.62, 0.35), "thumbip": (0.58, 0.3),
              "indexmcp": (0.5, 0.38)}
    for finger in ("index", "middle", "ring", "little"):
        points[f"{finger}pip"] = (0.5, 0.45)
        points[f"{finger}tip"] = (0.5, 0.75 if open_palm else 0.25)
    return points


class HandShapeTest(unittest.TestCase):
    def test_open_palm_fist_and_thumbs_up(self):
        self.assertEqual(hand_shape(_palm()), STOP)
        fist = _palm(open_palm=False)
        fist["thumbtip"], fist["thumbip"] = (0.53, 0.26), (0.55, 0.31)  # 拇指收进掌心
        self.assertIsNone(hand_shape(fist))
        thumbs = _palm(open_palm=False)
        thumbs["thumbtip"], thumbs["thumbip"] = (0.52, 0.80), (0.51, 0.55)
        self.assertEqual(hand_shape(thumbs), THUMBS_UP)
        self.assertIsNone(hand_shape({"wrist": (0.5, 0.5)}))


class GateTest(unittest.TestCase):
    def test_debounce_cooldown_and_wave(self):
        gate = GestureGate(confirm=2, cooldown=0.0)
        self.assertEqual(gate.push(STOP, 0.5, 0.0), STOP)  # 停手：立即生效，不等确认
        self.assertIsNone(gate.push(None, 0.5, 0.4))
        slow = GestureGate(confirm=2, cooldown=10.0)
        slow.push(THUMBS_UP, 0.5, 0.0)
        self.assertEqual(slow.push(THUMBS_UP, 0.5, 0.2), THUMBS_UP)
        slow.push(THUMBS_UP, 0.5, 0.4)
        self.assertIsNone(slow.push(THUMBS_UP, 0.5, 0.6))  # 冷却中
        wave = GestureGate(confirm=1, cooldown=0.0)
        outputs = [wave.push(STOP, x, t) for t, x in ((0.0, 0.40), (0.2, 0.52), (0.4, 0.40), (0.6, 0.52), (0.8, 0.40))]
        self.assertIn(WAVE, outputs)

    def test_eyes_poll_is_one_shot_and_fresh(self):
        eyes = Eyes()
        eyes._event = ("stop", 0.0)
        self.assertEqual(eyes.poll(0.5), "stop")
        self.assertIsNone(eyes.poll(0.6))
        eyes._event = ("stop", 0.0)
        self.assertIsNone(eyes.poll(9.0))  # 过期事件丢弃


class SnapshotTest(unittest.TestCase):
    def test_snapshot_waits_for_first_frame(self):
        eyes = Eyes()
        threading.Timer(0.1, lambda: setattr(eyes, "_cg", object())).start()
        with patch("robot.eyes.cgimage_jpeg", return_value=b"\xff\xd8fake") as encode:
            data = eyes.snapshot_jpeg(wait=0.8)
        self.assertTrue(data and data.startswith(b"\xff\xd8"))
        encode.assert_called_once()

    def test_snapshot_logs_when_no_frame_or_decode_fails(self):
        eyes = Eyes()
        buffer = io.StringIO()
        with contextlib.redirect_stdout(buffer):
            self.assertIsNone(eyes.snapshot_jpeg(wait=0.0))
        self.assertIn("[VLM] 抓帧失败", buffer.getvalue())
        eyes._cg = object()
        buffer = io.StringIO()
        with patch("robot.eyes.cgimage_jpeg", side_effect=RuntimeError("bad buffer")), \
                contextlib.redirect_stdout(buffer):
            self.assertIsNone(eyes.snapshot_jpeg())
        self.assertIn("bad buffer", buffer.getvalue())

    def test_feed_keeps_independent_image_even_when_gestures_off(self):
        eyes = Eyes()
        eyes.enabled = False
        with patch("robot.eyes.frame_cgimage", return_value="CG"), \
                patch("robot.eyes.pixel_format", return_value=0x42475241), \
                contextlib.redirect_stdout(io.StringIO()):
            eyes.feed(object(), object(), 0.0)
        self.assertEqual(eyes._cg, "CG")
        self.assertEqual(eyes.poll(0.1), None)

    def test_feed_decode_failure_is_logged_once_and_keeps_cache_empty(self):
        eyes = Eyes()
        buffer = io.StringIO()
        with patch("robot.eyes.frame_cgimage", side_effect=ValueError("cannot decode image data")), \
                contextlib.redirect_stdout(buffer):
            eyes.feed(object(), object(), 0.0)
            eyes.feed(object(), object(), 0.2)
        text = buffer.getvalue()
        self.assertIn("帧转图失败", text)
        self.assertIn("ValueError", text)
        self.assertEqual(text.count("帧转图失败"), 1)  # 同类错误只报一次，不刷 5FPS
        self.assertIsNone(eyes._cg)

    def test_scale_factor_caps_long_side(self):
        from robot.frame import scale_factor

        self.assertEqual(scale_factor(4000, 1000, 768), 768 / 4000)
        self.assertEqual(scale_factor(640, 480, 768), 1.0)
        self.assertEqual(scale_factor(0, 0, 768), 1.0)

    def test_encode_jpeg_caps_long_side(self):
        data = encode_jpeg(Image.new("RGB", (4000, 1000), "white"))
        self.assertTrue(data.startswith(b"\xff\xd8"))
        with Image.open(__import__("io").BytesIO(data)) as image:
            self.assertEqual(max(image.size), 768)


class GestureReactionTest(unittest.TestCase):
    def test_stop_mutes_only_while_speaking(self):
        fsm = main.ReachyFSM(FakeMini())
        duplex = Mock(spec=FakeDuplex)
        fsm._duplex = duplex
        fsm.react_gesture("stop", 0.0)
        self.assertFalse(fsm._interrupt.is_set())
        fsm.state = State.SPEAKING
        fsm.react_gesture("stop", 0.0)
        self.assertTrue(fsm._interrupt.is_set())
        duplex.clear_spk.assert_called_once()

    def test_wave_wakes_and_thumb_up_raises_valence(self):
        fsm = main.ReachyFSM(FakeMini())
        fsm.affect = Affect(doze_after=1)
        fsm.affect.update(5)
        self.assertTrue(fsm.affect.dozing)
        fsm.react_gesture("wave", 6.0)
        self.assertFalse(fsm.affect.dozing)
        before = fsm.affect.valence
        fsm.react_gesture("thumbs_up", 6.1)
        self.assertGreater(fsm.affect.valence, before)

    def test_gesture_actions_log_trigger_lines(self):
        fsm = main.ReachyFSM(FakeMini())
        fsm._duplex = Mock(spec=FakeDuplex)
        buffer = io.StringIO()
        with contextlib.redirect_stdout(buffer):
            fsm.react_gesture("wave", 0.0)
            fsm.react_gesture("thumbs_up", 0.1)
            fsm.state = State.SPEAKING
            fsm.react_gesture("stop", 0.2)
        out = buffer.getvalue()
        for name in ("stop", "wave", "thumbs_up"):
            self.assertIn(f"[GESTURE] 触发 {name}", out)

    def test_eyes_logs_enabled_state_once(self):
        buffer = io.StringIO()
        with contextlib.redirect_stdout(buffer):
            Eyes()
        self.assertIn("[GESTURE] 手势检测已启用", buffer.getvalue())
        buffer = io.StringIO()
        with patch("robot.eyes.config", replace(config, vision_gestures_enabled=False)), \
                contextlib.redirect_stdout(buffer):
            eyes = Eyes()
        self.assertFalse(eyes.enabled)
        self.assertIn("[GESTURE] 手势检测未启用（VISION_GESTURES_ENABLED=0）", buffer.getvalue())

    def test_gesture_config_flag_exists(self):
        self.assertIsInstance(config.vision_gestures_enabled, bool)
        with patch("robot.eyes.config", replace(config, vision_gestures_enabled=False)):
            eyes = Eyes()
        self.assertFalse(eyes.enabled)


if __name__ == "__main__":
    unittest.main()
