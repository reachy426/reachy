"""v2.0 表 3 动作预算：sway + hit 严格 = 1，ambient 最小，未知曲风有兜底。"""
import unittest

from music.budget import BUDGET, budget_for


class BudgetTest(unittest.TestCase):
    def test_shares_sum_to_one(self):
        for name, (_hg, _hh, sway, hit) in BUDGET.items():
            with self.subTest(preset=name):
                self.assertAlmostEqual(sway + hit, 1.0, places=9)

    def test_ambient_and_metal_are_the_extremes(self):
        self.assertEqual(min(v[3] for v in BUDGET.values()), BUDGET["ambient"][3])
        self.assertEqual(max(v[3] for v in BUDGET.values()), BUDGET["metal"][3])

    def test_thirteen_presets_covered(self):
        self.assertEqual(len(BUDGET), 13)
        self.assertIn("metal", BUDGET)

    def test_unknown_preset_falls_back(self):
        self.assertEqual(budget_for("nothing"), budget_for("pop"))
        self.assertEqual(budget_for(None), budget_for("pop"))


if __name__ == "__main__":
    unittest.main()
