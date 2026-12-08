"""`.env` 读写：保留注释/未知行、原子写、0600、diff 预览。"""

from __future__ import annotations

import os
import stat
import tempfile
import unittest
from pathlib import Path

from app import settings_store

SAMPLE = """# 顶部注释
LLM_MODE=auto
TTS_MODEL_SIZE=0.6b   # 行尾注释
# PROACTIVE_SPEAK=1
UNKNOWN_KEY=keep-me
"""


class EnvStoreTest(unittest.TestCase):
    def setUp(self) -> None:
        self.dir = tempfile.TemporaryDirectory()
        self.path = Path(self.dir.name) / ".env"
        self.path.write_text(SAMPLE, encoding="utf-8")

    def tearDown(self) -> None:
        self.dir.cleanup()

    def test_read_skips_comments(self) -> None:
        values = settings_store.read_env(self.path)
        self.assertEqual(values["LLM_MODE"], "auto")
        self.assertEqual(values["UNKNOWN_KEY"], "keep-me")
        self.assertNotIn("PROACTIVE_SPEAK", values)

    def test_replace_preserves_rest_of_file(self) -> None:
        settings_store.patch({"LLM_MODE": "local"}, self.path)
        text = self.path.read_text(encoding="utf-8")
        self.assertIn("# 顶部注释", text)
        self.assertIn("UNKNOWN_KEY=keep-me", text)
        self.assertIn("TTS_MODEL_SIZE=0.6b", text)
        self.assertIn("LLM_MODE=local", text)
        self.assertNotIn("LLM_MODE=auto", text)

    def test_append_new_key(self) -> None:
        settings_store.patch({"VISION_FPS": "9"}, self.path)
        self.assertEqual(settings_store.read_env(self.path)["VISION_FPS"], "9")
        self.assertIn("GUI 控制台写入", self.path.read_text(encoding="utf-8"))

    def test_none_comments_out_line(self) -> None:
        settings_store.patch({"LLM_MODE": None}, self.path)
        values = settings_store.read_env(self.path)
        self.assertNotIn("LLM_MODE", values)
        self.assertIn("# LLM_MODE=auto", self.path.read_text(encoding="utf-8"))

    def test_diff_only_changes(self) -> None:
        rows = settings_store.diff({"LLM_MODE": "auto", "VISION_FPS": "5"}, self.path)
        self.assertEqual([row["key"] for row in rows], ["VISION_FPS"])

    def test_permissions_are_0600_and_write_atomic(self) -> None:
        settings_store.patch({"VISION_FPS": "6"}, self.path)
        mode = stat.S_IMODE(os.stat(self.path).st_mode)
        self.assertEqual(mode, 0o600)
        self.assertEqual(list(self.path.parent.glob(".env.*.tmp")), [])

    def test_noop_does_not_rewrite(self) -> None:
        before = self.path.read_text(encoding="utf-8")
        self.assertEqual(settings_store.patch({"LLM_MODE": "auto"}, self.path), [])
        self.assertEqual(self.path.read_text(encoding="utf-8"), before)

    def test_duplicate_keys_collapse(self) -> None:
        self.path.write_text("LLM_MODE=auto\nLLM_MODE=cloud\n", encoding="utf-8")
        settings_store.patch({"LLM_MODE": "local"}, self.path)
        text = self.path.read_text(encoding="utf-8")
        self.assertEqual(text.count("LLM_MODE="), 1)


if __name__ == "__main__":
    unittest.main()
