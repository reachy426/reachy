"""语音点播工具：搜索/播放、404 选设备、401 刷新、无结果与 AppleScript 兜底。"""
import contextlib
import email.message
import io
import json
import unittest
import urllib.error
from unittest.mock import Mock, patch

import httpx

from config import config
from music import player_control
from music.spotify import SpotifyWebApi


class _Api:
    def __init__(self, script):
        self.script = list(script)
        self.calls = []

    def _call(self, method, path, *, params=None, body=None, allow_401=True, allow_404=False):
        self.calls.append((method, path, params, body))
        if not self.script:
            return 204, {}
        return self.script.pop(0)


def _track(uri="spotify:track:1", name="Gamesofluck", artist="Parcels"):
    return {"tracks": {"items": [{"uri": uri, "name": name,
                                  "artists": [{"name": artist}]}]}}


class SearchPlayTest(unittest.TestCase):
    def test_success_returns_natural_message(self):
        api = _Api([(200, _track()), (204, {})])
        from dataclasses import replace

        with patch("music.player_control.config", replace(config, spotify_client_id="client")), \
                patch("music.player_control.SpotifyWebApi", return_value=api):
            message = player_control.play_track("Gamesofluck", "Parcels")
        self.assertEqual(message, "已开始播放《Gamesofluck》 - Parcels")
        self.assertEqual(api.calls[0][1], "/search")
        self.assertIn('track:"Gamesofluck"', api.calls[0][2]["q"])
        self.assertEqual(api.calls[1][:2], ("PUT", "/me/player/play"))
        self.assertEqual(api.calls[1][3], {"uris": ["spotify:track:1"]})

    def test_404_picks_device_and_retries_once(self):
        devices = {"devices": [{"id": "dev-1", "is_active": False},
                               {"id": "dev-2", "is_active": True}]}
        api = _Api([(200, _track()), (404, {}), (200, devices), (204, {})])
        with patch("music.player_control._api", return_value=api):
            message = player_control.play_track("Song")
        self.assertIn("已开始播放", message)
        retry = api.calls[-1]
        self.assertEqual(retry[2], {"device_id": "dev-2"})

    def test_no_device_is_reported_not_faked(self):
        api = _Api([(200, _track()), (404, {}), (200, {"devices": []})])
        with patch("music.player_control._api", return_value=api):
            message = player_control.play_track("Song")
        self.assertIn("没有可用的 Spotify 播放设备", message)
        self.assertNotIn("已开始播放", message)
        self.assertEqual(len(api.calls), 3)

    def test_no_search_result_and_empty_query(self):
        api = _Api([(200, {"tracks": {"items": []}}), (200, {"tracks": {"items": []}})])
        with patch("music.player_control._api", return_value=api):
            self.assertIn("没搜到", player_control.play_track("不存在"))
            self.assertIn("需要歌名", player_control.play_track("  "))

    def test_spotify_error_is_reported(self):
        def boom(*_a, **_k):
            raise RuntimeError("HTTP 500")

        api = Mock()
        api._call.side_effect = boom
        with patch("music.player_control._api", return_value=api), \
                patch("music.player_control.SpotifyError", RuntimeError):
            self.assertIn("Spotify 暂时不可用", player_control.play_track("Song"))


class FallbackTest(unittest.TestCase):
    def test_no_client_id_opens_search_without_faking_playback(self):
        buffer = io.StringIO()
        with patch("music.player_control._api", return_value=None), \
                patch("music.player_control.subprocess.run") as run, \
                contextlib.redirect_stdout(buffer):
            message = player_control.play_track("晴天", "周杰伦")
        self.assertIn("spotify:search:", run.call_args[0][0][1])
        self.assertIn("未配置 Spotify Web API 授权", message)
        self.assertNotIn("已开始播放", message)


class TokenRefreshTest(unittest.TestCase):
    def test_401_clears_token_and_retries(self):
        api = SpotifyWebApi("client")
        api._token = {"access_token": "old", "obtained": 1e12, "expires_in": 3600}
        calls = {"count": 0}

        class _Response:
            status = 200

            def __enter__(self):
                return self

            def __exit__(self, *_exc):
                return False

            def read(self):
                return b'{"ok": true}'

        def opener(request, timeout=3):
            calls["count"] += 1
            if calls["count"] == 1:
                raise urllib.error.HTTPError(request.full_url, 401, "unauth",
                                              email.message.Message(), None)
            return _Response()

        with patch("music.spotify.urllib.request.urlopen", opener), \
                patch.object(api, "_ensure_token", side_effect=["old", "new"]):
            status, payload = api._call("GET", "/me/player")
        self.assertEqual((status, payload, calls["count"]), (200, {"ok": True}, 2))
        self.assertEqual(api._token, {})


def sse(*deltas):
    events = (f'data: {json.dumps({"choices": [{"delta": d}]})}\n\n' for d in deltas)
    return httpx.Response(200, text="".join(events) + "data: [DONE]\n\n")


class ToolDispatchTest(unittest.IsolatedAsyncioTestCase):
    async def test_play_tool_runs_off_loop_and_reports_result(self):
        from brain.chat import HybridChat
        from brain.chat_api import CloudClient, LocalClient

        requests = []

        def handler(request):
            body = json.loads(request.content)
            requests.append(body)
            if len(requests) == 1:
                return sse({"tool_calls": [{"index": 0, "id": "call_p", "function": {
                    "name": "play_spotify_track",
                    "arguments": '{"query":"Gamesofluck","artist":"Parcels"}'}}]})
            return sse({"content": "好的，正在放。"})

        local = Mock(spec=LocalClient, model="local")
        buffer = io.StringIO()
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            with patch("brain.chat_api._cloud_session", return_value=client), \
                    patch("brain.chat_api.vision_available", return_value=False), \
                    patch("brain.cloud_turn.player_control.play_track",
                          return_value="已开始播放《Gamesofluck》 - Parcels") as play, \
                    contextlib.redirect_stdout(buffer):
                chat = HybridChat(mode="auto", local=local, cloud=CloudClient("t", "deepseek-chat"))
                text = [seg async for seg in chat.stream_sentences("放首歌")]
        play.assert_called_once_with("Gamesofluck", "Parcels")
        self.assertIn("play_spotify_track", [t["function"]["name"] for t in requests[0]["tools"]])
        self.assertIn("已开始播放", json.dumps(requests[1]["messages"], ensure_ascii=False))
        self.assertIn("[TOOL] 调用 play_spotify_track", buffer.getvalue())
        self.assertIn("正在放", "".join(text))


if __name__ == "__main__":
    unittest.main()
