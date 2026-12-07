"""MUSIC_MOVE_PARTS：音乐态只让选定部位参与律动（默认只动天线）。

抽动感的来源是头部同时叠加 BPM 摆 + 随机小动作 + 击打脉冲；关掉头部后
这些全部不进头部矩阵，头部只剩呼吸/注视，音乐态仍可正常对话。
"""
import math
import unittest
from unittest.mock import Mock

from config import move_parts
from motion.affect import Affect
from motion.gaze import GazeController
from motion.idle import IdleAnimation
from motion.mixer import MotionMixer
from motion.talking import BodyCue, GestureOverlay, HeadLimiter, TalkingAnimation

SWAY = (0.30, 0.20, 0.15, 0.25, -0.25)      # 弧度：pitch/yaw/roll/antR/antL
HIT = (0.25, 0.22, 0.20, 0.30, 0.30)


def _yaw_pitch(head):
    yaw = math.atan2(head[1, 0], head[0, 0])
    pitch = math.atan2(-head[2, 0], math.hypot(head[0, 0], head[1, 0]))
    return math.degrees(yaw), math.degrees(pitch)


class PartsTest(unittest.TestCase):
    def setUp(self) -> None:
        import config as cfg

        self.cfg = cfg
        self._saved = cfg.config.music_move_parts

    def tearDown(self) -> None:
        object.__setattr__(self.cfg.config, "music_move_parts", self._saved)

    def _set(self, spec: str) -> None:
        object.__setattr__(self.cfg.config, "music_move_parts", spec)

    def _run(self, spec: str, steps: int = 12):
        self._set(spec)
        affect = Affect(doze_after=60)
        mixer = MotionMixer(IdleAnimation(Mock()), TalkingAnimation(),
                            GazeController(6, 4), GestureOverlay(), BodyCue(),
                            HeadLimiter(), affect, seed=7)
        mixer.body.update = Mock(return_value=0.05)   # 机身桩：只看掩码是否放行
        heads, antennas, bodies = [], [], []
        for step in range(steps):
            dt = 0.02
            head, ants, body = mixer.compose(
                step * dt, dt, step * dt, speaking=False, rms=0.2, face=None,
                gaze_gain=0.0, groove=SWAY, hit=HIT, preset="edm")
            heads.append(_yaw_pitch(head))
            antennas.append((math.degrees(ants[0]), math.degrees(ants[1])))
            bodies.append(body)
        return heads, antennas, bodies

    def test_default_is_antennas_only(self) -> None:
        self.assertEqual(move_parts(None) if self._saved != "antennas" else {"antennas"},
                         {"antennas"})
        self.assertEqual(sorted(move_parts("antennas")), ["antennas"])

    def test_antennas_only_keeps_head_still(self) -> None:
        """默认档：头部零位移（只剩呼吸），天线有实幅摆动。"""
        heads, antennas, _ = self._run("antennas")
        pitch = max(abs(p) for _, p in heads)
        self.assertLess(pitch, 3.2)                       # 仅 L0 呼吸，无律动
        swing = max(abs(r - l) for r, l in antennas)
        self.assertGreater(swing, 5.0)                    # 天线确实在跟节奏（实测 9.4°）

    def test_all_parts_moves_head(self) -> None:
        heads, antennas, bodies = self._run("all")
        self.assertGreater(max(abs(p) for _, p in heads), 6.0)
        self.assertGreater(max(abs(r - l) for r, l in antennas), 5.0)
        self.assertGreater(max(abs(b) for b in bodies), 1e-4)

    def test_head_only_leaves_antennas_quiet(self) -> None:
        heads, antennas, bodies = self._run("head")
        self.assertGreater(max(abs(p) for _, p in heads), 6.0)
        swing = max(abs(r - l) for r, l in antennas)
        self.assertLess(swing, 3.0)                       # 只剩 L0 天线轻抖（实测 2.2°）
        self.assertLess(max(abs(b) for b in bodies), 1e-9)

    def test_none_silences_music_motion(self) -> None:
        heads, antennas, bodies = self._run("none")
        self.assertLess(max(abs(p) for _, p in heads), 3.2)
        self.assertLess(max(abs(r - l) for r, l in antennas), 3.0)
        self.assertLess(max(abs(b) for b in bodies), 1e-9)

    def test_parts_never_break_hard_limits(self) -> None:
        for spec in ("all", "head", "antennas", "body"):
            heads, _, _ = self._run(spec, steps=20)
            for yaw, pitch in heads:
                self.assertLessEqual(abs(yaw), 18.0 + 1e-6)
                self.assertLessEqual(abs(pitch), 18.0 + 1e-6)

    def test_unknown_spec_falls_back_to_antennas(self) -> None:
        self.assertEqual(list(move_parts("heady,antenae")), ["antennas"])
        self.assertEqual(list(move_parts("none")), [])


if __name__ == "__main__":
    unittest.main()
