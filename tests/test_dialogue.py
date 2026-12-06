import math
import pathlib
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

from brain.dialogue_log import append_turn, recent_messages
from brain.memory import Memory
from config import config
from motion.talking import BodyCue, TalkingAnimation


class DialogueLogTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        path = Path(temp.name) / "dialogue.jsonl"
        self.enterContext(patch("brain.dialogue_log.config", replace(
            config, dialogue_log=str(path), dialogue_md=str(path.with_suffix(".md")))))

    def test_markdown_log_keeps_full_text(self):
        with tempfile.TemporaryDirectory() as tmp:
            settings = replace(config, dialogue_log=f"{tmp}/d.jsonl", dialogue_md=f"{tmp}/d.md")
            with patch("brain.dialogue_log.config", settings):
                append_turn(1, "cloud", "你手里拿的是什么", "是一个马克杯。" * 20, False)
                append_turn(2, "local", "再说一遍", "好。", True)
                text = (pathlib.Path(tmp) / "d.md").read_text(encoding="utf-8")
        self.assertIn("# Reachy 对话记录", text)
        self.assertIn("**你**：你手里拿的是什么", text)
        self.assertIn("是一个马克杯。" * 20, text)   # 不截断
        self.assertIn("（被打断）", text)

    async def test_full_reply_reloads_and_interrupted_does_not(self):
        reply = "第一句完整回复。\n第二句也要保留，不能只留四十个字。"
        append_turn(1, "cloud", "用户原话", reply, False)
        append_turn(2, "cloud", "被打断", "只说了一半", True)
        self.assertEqual(recent_messages(), [
            {"role": "user", "content": "用户原话"}, {"role": "assistant", "content": reply},
        ])
        memory = Memory(Path(tempfile.mkdtemp()) / "profile.json")
        self.addAsyncCleanup(memory.close)
        await memory.load()
        self.assertEqual(memory.recent[-1]["content"], reply)

    def test_speech_motion_has_a_floor_and_body_returns_to_zero(self):
        head, antennas = TalkingAnimation().pose_at(0.2, 0)
        self.assertGreater(abs(head[1, 0]) + abs(head[2, 0]), 0.01)
        self.assertGreater(max(abs(a) for a in antennas), math.radians(8))
        cue = BodyCue()
        cue.nudge(0, 4)
        self.assertAlmostEqual(math.degrees(cue.update(0.1, 0.04)), 12 * 0.04, places=5)
        self.assertEqual(cue.update(1.2, 1), 0)
