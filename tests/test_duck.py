"""开口降音：单次快照、冷却、恢复与看门狗。"""
import unittest
from dataclasses import replace
from unittest.mock import patch

from config import config
from music import duck


def _settings(**over):
    base = {"music_duck_on_speech": True, "music_speech_action": "duck",
            "music_duck_ratio": 0.2}
    base.update(over)
    return replace(config, **base)


class DuckTest(unittest.TestCase):
    def setUp(self):
        duck.reset()

    def _duck(self, volume=60, settings=None):
        with patch("music.duck.config", settings or _settings()), \
                patch("music.duck.player_api.api", return_value=None), \
                patch("music.duck.player_api.now_playing",
                      return_value={"playing": True, "volume": volume}), \
                patch("music.duck._apply_volume", return_value="ok") as apply:
            message = duck.duck_on_speech()
        return message, apply

    def test_repeated_speech_ducks_once_and_restores_original(self):
        message, apply = self._duck(60)
        self.assertEqual(message, "ok")
        apply.assert_called_once_with(12)
        for _ in range(2):  # 冷却内再次开口
            message, apply = self._duck(12)
            self.assertEqual(message, "")
            apply.assert_not_called()
        with patch("music.duck._apply_volume", return_value="ok") as restore:
            duck.restore_after_turn()
        restore.assert_called_once_with(60)  # 恢复到最初音量，不是 12
        self.assertFalse(duck.ducked())
        duck.restore_after_turn()  # 幂等

    def test_later_speech_while_ducked_keeps_first_snapshot(self):
        with patch("music.duck.time.monotonic", return_value=100.0):
            self._duck(60)
        with patch("music.duck.time.monotonic", return_value=103.0), \
                patch("music.duck.player_api.api", return_value=None), \
                patch("music.duck.player_api.now_playing",
                      return_value={"playing": True, "volume": 12}), \
                patch("music.duck._apply_volume") as apply:
            self.assertEqual(duck.duck_on_speech(), "")
        apply.assert_not_called()
        self.assertEqual(duck.snapshot()["saved_volume"], 60)

    def test_low_or_unknown_volume_is_not_ducked(self):
        for volume in (0, 3, 5, None):
            with self.subTest(volume=volume):
                duck.reset()
                message, apply = self._duck(volume)
                self.assertEqual(message, "")
                apply.assert_not_called()
                self.assertFalse(duck.ducked())

    def test_control_mark_prevents_restore(self):
        self._duck(80)
        duck.control_mark()
        with patch("music.duck._apply_volume") as restore:
            self.assertEqual(duck.restore_after_turn(), "")
        restore.assert_not_called()

    def test_stale_watchdog_restores(self):
        with patch("music.duck.time.monotonic", return_value=200.0):
            self._duck(50)
        with patch("music.duck.time.monotonic", return_value=231.0), \
                patch("music.duck._apply_volume", return_value="ok") as restore:
            self.assertEqual(duck.restore_if_stale(), "ok")
        restore.assert_called_once_with(50)

    def test_pause_action_resumes(self):
        settings = _settings(music_speech_action="pause")
        with patch("music.duck.config", settings), \
                patch("music.duck.player_api.api", return_value=None), \
                patch("music.duck.player_api.now_playing",
                      return_value={"playing": True, "volume": 70}), \
                patch("music.duck.player_api.applescript", return_value=True), \
                patch("music.duck.request_refresh"):
            self.assertIn("暂停", duck.duck_on_speech())
            self.assertTrue(duck.snapshot()["paused"])
            self.assertIn("恢复播放", duck.restore_after_turn())
        self.assertFalse(duck.ducked())

    def test_disabled_and_cooldown_window(self):
        with patch("music.duck.config", _settings(music_duck_on_speech=False)), \
                patch("music.duck.player_api.now_playing") as now:
            self.assertEqual(duck.duck_on_speech(), "")
        now.assert_not_called()
        with patch("music.duck.time.monotonic", return_value=10.0):
            self._duck(60)
        duck.reset()
        with patch("music.duck.time.monotonic", return_value=11.0), \
                patch("music.duck.player_api.api", return_value=None), \
                patch("music.duck.player_api.now_playing",
                      return_value={"playing": True, "volume": 60}), \
                patch("music.duck._apply_volume") as apply:
            duck.duck_on_speech()
            duck.duck_on_speech()
        self.assertEqual(apply.call_count, 1)


if __name__ == "__main__":
    unittest.main()
