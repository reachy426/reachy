"""情绪状态机：衰减、打盹/唤醒、标签驱动（纯 CPU，无模型）。"""
import contextlib
import io
import unittest

from motion.affect import NEUTRAL_AROUSAL, Affect


class AffectTest(unittest.TestCase):
    def test_valence_decays_and_arousal_returns_to_neutral(self):
        affect = Affect(doze_after=3600, valence_tau=60, arousal_tau=60)
        affect.on_tag("laugh", 0.0)
        self.assertGreater(affect.valence, 0.15)
        self.assertGreater(affect.arousal, NEUTRAL_AROUSAL)
        for step in range(1, 200):  # 约 100 个时间常数
            affect.update(step * 3.0)
        self.assertLess(abs(affect.valence), 0.01)
        self.assertLess(abs(affect.arousal - NEUTRAL_AROUSAL), 0.01)

    def test_doze_after_idle_then_wake_on_speech(self):
        affect = Affect(doze_after=600)
        affect.update(300)
        self.assertFalse(affect.dozing)
        affect.update(600)
        self.assertTrue(affect.dozing)
        cold = affect.breath_rate
        affect.on_speech(601)
        self.assertFalse(affect.dozing)
        self.assertGreaterEqual(affect.arousal, 0.55)
        self.assertGreater(affect.breath_rate, cold)
        affect.update(700)
        self.assertFalse(affect.dozing)  # 唤醒后重新计时

    def test_tag_effects_and_interrupt_bump(self):
        affect = Affect()
        affect.on_tag("shake", 0)
        self.assertLess(affect.valence, 0.0)
        low = affect.valence
        affect.on_tag("agree", 1)
        self.assertGreater(affect.valence, low)
        before = affect.arousal
        affect.on_interrupt(2)
        self.assertGreater(affect.arousal, before)
        affect.on_tag("no_such_tag", 3)
        self.assertLessEqual(affect.arousal, 1.0)

    def test_derived_biases_track_arousal_and_doze(self):
        awake, dozing = Affect(doze_after=60), Affect(doze_after=60)
        awake.arousal = 1.0
        dozing.update(120)  # 无交互 → 打盹
        self.assertTrue(dozing.dozing)
        self.assertEqual(dozing.gaze_gain, 0.0)        # 打盹不追脸
        self.assertGreater(awake.gaze_gain, 0.0)
        self.assertAlmostEqual(dozing.antenna_base, -35.0)  # 天线垂落
        self.assertGreater(awake.antenna_base, dozing.antenna_base)
        self.assertGreaterEqual(dozing.pitch_offset, 10.0)  # 肉眼可见低头
        self.assertLessEqual(dozing.pitch_offset, 12.0)
        self.assertLess(awake.pitch_offset, 0.0)       # 兴奋微抬头

    def test_busy_states_freeze_doze_timer(self):
        affect = Affect(doze_after=10)
        for step in range(61):
            affect.update(float(step), active=True)  # THINKING/SPEAKING：忙态不计空闲
        self.assertFalse(affect.dozing)
        affect.update(62.0)
        affect.update(80.0)
        self.assertTrue(affect.dozing)

    def test_doze_and_wake_print_state_transitions(self):
        affect = Affect(doze_after=5, arousal_tau=1)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            for step in range(30):
                affect.update(float(step))
        self.assertIn("[AFFECT] 进入打盹", out.getvalue())
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            affect.on_speech(40.0)
        self.assertIn("[AFFECT] 唤醒", out.getvalue())
        self.assertFalse(affect.dozing)
        self.assertEqual(affect.gaze_gain > 0.0, True)



if __name__ == "__main__":
    unittest.main()
