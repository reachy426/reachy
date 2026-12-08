"""设置声明表、校验与库目录。"""

from __future__ import annotations

import json
import os
import unittest
from pathlib import Path
from unittest import mock

from app import catalog
from app.catalog_settings import BY_ENV, SETTINGS

ROOT = Path(__file__).resolve().parents[1]


class CoverageTest(unittest.TestCase):
    def test_every_settings_field_declared(self) -> None:
        self.assertEqual(catalog.coverage_gaps(), [])

    def test_env_keys_unique_and_secret_marked(self) -> None:
        envs = [row["env"] for row in SETTINGS]
        self.assertEqual(len(envs), len(set(envs)))
        for key in catalog.SECRET_ENVS:
            self.assertIn(key, BY_ENV)

    def test_restart_levels_known(self) -> None:
        allowed = {"hot", "tts", "stt", "llm", "vlm", "session", "process"}
        for row in SETTINGS:
            self.assertIn(row["restart"], allowed, row["env"])


class ValidateTest(unittest.TestCase):
    def test_bool_int_float_coerced(self) -> None:
        cleaned = catalog.validate({"PROACTIVE_SPEAK": "1", "VISION_FPS": "7",
                                    "VISION_EMA": "0.3"})
        self.assertIs(cleaned["PROACTIVE_SPEAK"], True)
        self.assertEqual(cleaned["VISION_FPS"], 7)
        self.assertAlmostEqual(cleaned["VISION_EMA"], 0.3)

    def test_out_of_range_rejected(self) -> None:
        with self.assertRaises(catalog.CatalogError):
            catalog.validate({"VISION_FPS": "99"})

    def test_bad_choice_rejected(self) -> None:
        with self.assertRaises(catalog.CatalogError):
            catalog.validate({"LLM_MODE": "quantum"})

    def test_unknown_key_rejected(self) -> None:
        with self.assertRaises(catalog.CatalogError):
            catalog.validate({"NOPE": "1"})

    def test_apply_marks_restart_and_skips_secrets(self) -> None:
        with mock.patch.dict(os.environ, {}, clear=False):
            result = catalog.apply_values({"STT_INITIAL_PROMPT": "synthetic", "DEEPSEEK_API_KEY": "sk-x"})
        self.assertIn("stt", result["needsRestart"])
        self.assertEqual(BY_ENV["STT_ENGINE"]["restart"], "process")
        self.assertNotIn("DEEPSEEK_API_KEY", [row["key"] for row in result["diff"]])

    def test_rejects_invalid_numbers_and_multiline_values(self) -> None:
        for values in ({"VISION_EMA": "nan"}, {"VISION_FPS": "4.5"},
                       {"LLM_MODEL": "synthetic\nMIXER_HZ=20"}, {"LLM_MODEL": 123}):
            with self.subTest(values=values), self.assertRaises(catalog.CatalogError):
                catalog.validate(values)

    def test_catalog_rows_carry_values(self) -> None:
        rows = catalog.settings_catalog()["items"]
        by_env = {row["env"]: row for row in rows}
        self.assertEqual(by_env["LLM_MODE"]["type"], "choice")
        self.assertTrue(by_env["DEEPSEEK_API_KEY"]["secret"])
        self.assertIn("value", by_env["VISION_FPS"])


class LibraryTest(unittest.TestCase):
    def test_emotions_and_dances_complete(self) -> None:
        lib = catalog.library_catalog()
        emotions = json.loads((ROOT / "motion/emotions.json").read_text(encoding="utf-8"))
        dances = json.loads((ROOT / "motion/dances.json").read_text(encoding="utf-8"))
        self.assertEqual({r["name"] for r in lib["emotions"]}, {r["name"] for r in emotions})
        self.assertEqual({r["name"] for r in lib["dances"]}, {r["name"] for r in dances})
        self.assertTrue(all("cached" in row for row in lib["emotions"]))

    def test_fx_and_music_presets_exposed(self) -> None:
        lib = catalog.library_catalog()
        self.assertIn("eve_cute", lib["fx"])
        self.assertGreaterEqual(len(lib["music"]), 12)
        self.assertEqual(lib["drumEngines"], ["adtof", "v2", "legacy", "rt"])


if __name__ == "__main__":
    unittest.main()
