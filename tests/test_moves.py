"""动作名解析、鼓点保持、SenseVoice 情绪字段。"""
import math
import unittest

from brain.stt_sensevoice import parse_result
from motion.affect import Affect
from motion.hit_hold import HOLD, HitHold
from motion.life_moves import apply
from motion.player import MovePlayer, catalog_tag
from motion.think import ThinkLayer


class CatalogTest(unittest.TestCase):
    def test_named_move_and_dance(self):
        self.assertEqual(catalog_tag("看这个 [move:amazed1]"), ("emotions", "amazed1"))
        self.assertEqual(catalog_tag("[dance:chicken_peck] 来"), ("dances", "chicken_peck"))
        self.assertIsNone(catalog_tag("[move:not_a_move]"))

    def test_emotion_split_from_text(self):
        text, emotion, drop = parse_result("你好", "<|HAPPY|>", "<|zh|>")
        self.assertEqual((text, emotion, drop), ("你好", "happy", False))
        self.assertTrue(parse_result("こんにちは", "<|HAPPY|>", "<|ja|>")[2])
        self.assertIsNone(parse_result("嗯", "<|EMO_UNKNOWN|>", "<|zh|>")[1])


class HitHoldTest(unittest.TestCase):
    def test_kick_holds_then_releases(self):
        class Feat:
            paused = False
            kick = 0.8
            snare = 0.0
            hat = 0.0

        hold = HitHold()
        hold.note(Feat(), 1.0)
        held = hold.add((0, 0, 0, 0, 0), 1.05)
        self.assertGreater(held[0], math.radians(2))
        released = hold.add((0, 0, 0, 0, 0), 1.0 + HOLD + 0.01)
        self.assertEqual(released[0], 0.0)

    def test_four_tuple_pose_does_not_crash(self):
        class Feat:
            paused = False
            kick = 0.8
            snare = 0.0
            hat = 0.0

        hold = HitHold()
        hold.note(Feat(), 1.0)
        held = hold.add((0.1, 0.0, 0.0, 0.0), 1.05)
        self.assertEqual(len(held), 5)
        self.assertGreater(held[0], 0.1)
        self.assertEqual(hold.add((0.1, 0.2, 0.3, 0.4), 0.0)[4], 0.0)


class _State:
    def __init__(self, name: str) -> None:
        self.name = name


class LifeMoveTest(unittest.TestCase):
    def test_sleep_wake_and_knock(self):
        affect = Affect(doze_after=10, now=0)
        affect.update(10)
        fsm = type("F", (), {"affect": affect, "moves": MovePlayer(), "state": _State("LISTENING")})()
        apply(fsm, 10, face=None, idle=True, music_on=False)
        self.assertEqual(fsm.moves._want, ("emotions", "mini-deep-sleep"))
        affect.on_speech(11)
        apply(fsm, 11, face=object(), idle=True, music_on=False)
        self.assertEqual(fsm.moves._want, ("emotions", "wake-mini-up"))
        affect.doze_after = 10_000
        affect.update(200)
        fsm.__dict__["_knocked"] = False
        apply(fsm, 200, face=None, idle=True, music_on=False)
        self.assertEqual(fsm.moves._want, ("emotions", "toc-toc-toc"))
        fsm.state = _State("SPEAKING")
        apply(fsm, 200, face=None, idle=False, music_on=False)
        self.assertIsNone(fsm.moves._want)


if __name__ == "__main__":
    unittest.main()


class ThinkTest(unittest.TestCase):
    def test_vision_questions_never_retract(self):
        layer = ThinkLayer(seed=1)
        modes = {layer.begin(0.0, "你看到了什么") for _ in range(40)}
        self.assertEqual(modes, {0, 1})
        self.assertEqual({layer.begin(0.0, "摄像头里是谁") for _ in range(20)}, {0, 1})

    def test_three_modes_rotate_and_pose_expires(self):
        layer = ThinkLayer(seed=2)
        self.assertEqual({layer.begin(0.0, "讲个笑话") for _ in range(60)}, {0, 1, 2})
        while True:
            if layer.begin(0.0, "讲个笑话") == 1:
                break
        tilt = layer.pose(1.0)
        assert tilt is not None
        self.assertGreater(abs(tilt[1]), math.radians(4))
        self.assertIsNone(layer.pose(99.0))
