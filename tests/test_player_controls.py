"""播放控制工具与开口降音/恢复（不触网、不启 osascript）。"""
import contextlib
import io
import json
import unittest
from dataclasses import replace
from unittest.mock import Mock, patch

import httpx

from config import config
from music import player_api, player_control


class _Api:
    def __init__(self, script):
        self.script, self.calls = list(script), []

    def _call(self, method, path, *, params=None, body=None, allow_401=True, allow_404=False):
        self.calls.append((method, path, params))
        return self.script.pop(0) if self.script else (204, {})


class RetryTest(unittest.TestCase):
    def test_call_retries_with_selected_device_on_404(self):
        api = _Api([(404, {}), (200, {"devices": [{"id": "dev-a"}]}), (204, {})])
        status = player_api.call(api, "POST", "/me/player/next")  # ty: ignore[invalid-argument-type]
        self.assertEqual(status, 204)
        self.assertEqual(api.calls[-1][2], {"device_id": "dev-a"})

    def test_call_reports_404_without_devices(self):
        api = _Api([(404, {}), (200, {"devices": []})])
        self.assertEqual(player_api.call(api, "PUT", "/me/player/pause"), 404)  # ty: ignore[invalid-argument-type]


class ControlMessageTest(unittest.TestCase):
    def test_success_messages_and_control_mark(self):
        cases = {
            "next": (player_api.next_track, "切下一首成功。"),
            "previous": (player_api.previous_track, "回上一首成功。"),
            "pause": (player_api.pause, "暂停成功。"),
            "resume": (player_api.resume, "继续播放成功。"),
        }
        for name, (fn, expected) in cases.items():
            with self.subTest(action=name):
                player_control._STATE["controlled"] = False
                with patch("music.player_api.api", return_value=_Api([(204, {})])), \
                        patch("music.player_control.request_refresh"):
                    result = player_control._run(expected.split("成功")[0], fn)
                self.assertEqual(result, expected)
                self.assertTrue(player_control._STATE["controlled"])

    def test_set_volume_clamps_and_validates(self):
        api = _Api([(204, {})])
        with patch("music.player_api.api", return_value=api), \
                patch("music.player_control.request_refresh"):
            self.assertEqual(player_control.set_volume(150), "音量已设为 100%。")
        self.assertEqual(api.calls[0][2], {"volume_percent": 100})
        self.assertIn("0–100", player_control.set_volume("loud"))  # ty: ignore[invalid-argument-type]

    def test_403_and_404_messages_are_honest(self):
        with patch("music.player_api.api", return_value=_Api([(403, {})])):
            message = player_control.next_track()
        self.assertIn("授权不足", message)
        self.assertNotIn("成功", message)
        with patch("music.player_api.api", return_value=_Api([(404, {}), (200, {"devices": []})])):
            self.assertIn("没有可用的 Spotify 播放设备", player_control.pause_playback())

    def test_no_api_is_explicit(self):
        with patch("music.player_api.api", return_value=None):
            self.assertIn("未配置 Spotify Web API 授权", player_control.resume_playback())


class DuckTest(unittest.TestCase):
    def setUp(self):
        player_control._STATE.update(ducked=False, saved_volume=None, paused=False, controlled=False)
        self.settings = replace(config, music_duck_on_speech=True,
                                music_speech_action="duck", music_duck_ratio=0.2)

    def test_speech_ducks_then_restores_for_plain_chat(self):
        with patch("music.player_control.config", self.settings), \
                patch("music.player_api.api", return_value=None), \
                patch("music.player_api.now_playing",
                      return_value={"playing": True, "volume": 60, "name": "", "artist": ""}), \
                patch("music.player_control.set_volume", return_value="音量已设为 12%。") as duck, \
                patch("music.player_control._run") as run:
            self.assertEqual(player_control.duck_on_speech(), "音量已设为 12%。")
            duck.assert_called_with(12)
            player_control.restore_after_turn()
        duck.assert_any_call(60)
        run.assert_not_called()  # duck 模式不暂停

    def test_control_during_turn_wins(self):
        with patch("music.player_control.config", self.settings), \
                patch("music.player_api.api", return_value=None), \
                patch("music.player_api.now_playing",
                      return_value={"playing": True, "volume": 80, "name": "", "artist": ""}), \
                patch("music.player_control.set_volume") as duck:
            player_control.duck_on_speech()
            player_control.control_mark()  # 本轮用户切歌/暂停
            player_control.restore_after_turn()
        duck.assert_called_once_with(16)  # 只降音一次，不覆盖新状态

    def test_pause_action_and_resume(self):
        settings = replace(self.settings, music_speech_action="pause")
        with patch("music.player_control.config", settings), \
                patch("music.player_api.api", return_value=None), \
                patch("music.player_api.now_playing",
                      return_value={"playing": True, "volume": 50, "name": "", "artist": ""}), \
                patch("music.player_api.applescript", return_value=True), \
                patch("music.player_control.request_refresh"):
            self.assertIn("已暂停音乐", player_control.duck_on_speech())
            player_control.restore_after_turn()
        self.assertFalse(player_control._STATE["paused"])

    def test_disabled_is_noop(self):
        with patch("music.player_control.config", replace(self.settings, music_duck_on_speech=False)), \
                patch("music.player_api.now_playing") as now:
            self.assertEqual(player_control.duck_on_speech(), "")
        now.assert_not_called()


def sse(*deltas):
    events = (f'data: {json.dumps({"choices": [{"delta": d}]})}\n\n' for d in deltas)
    return httpx.Response(200, text="".join(events) + "data: [DONE]\n\n")


class VolumeToolDispatchTest(unittest.IsolatedAsyncioTestCase):
    async def test_set_volume_tool_passes_argument_on_thread(self):
        from brain.chat import HybridChat
        from brain.chat_api import CloudClient, LocalClient

        requests = []

        def handler(request):
            body = json.loads(request.content)
            requests.append(body)
            if len(requests) == 1:
                return sse({"tool_calls": [{"index": 0, "id": "call_v", "function": {
                    "name": "set_volume", "arguments": '{"volume":42}'}}]})
            return sse({"content": "好，音量调低了。"})

        local = Mock(spec=LocalClient, model="local")
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            with patch("brain.chat_api._cloud_session", return_value=client), \
                    patch("brain.chat_api.vision_available", return_value=False), \
                    patch("brain.cloud_turn.player_control.set_volume",
                          return_value="音量已设为 42%。") as volume, \
                    contextlib.redirect_stdout(io.StringIO()):
                chat = HybridChat(mode="auto", local=local, cloud=CloudClient("t", "deepseek-chat"))
                await anext(chat.stream_sentences("小点声"))
        volume.assert_called_once_with(42)


if __name__ == "__main__":
    unittest.main()
