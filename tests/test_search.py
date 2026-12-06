import asyncio
import json
import unittest
from dataclasses import replace
from typing import cast
from unittest.mock import AsyncMock, Mock, patch

import httpx

from brain.chat import HybridChat
from brain.chat_api import CloudClient, LocalClient, cloud_error, make_chat
from brain.search import SEARCH_UNAVAILABLE, Search
from brain.speak import stream_speak
from config import config


def sse(*deltas):
    events = (f'data: {json.dumps({"choices": [{"delta": d}]})}\n\n' for d in deltas)
    return httpx.Response(200, text="".join(events) + "data: [DONE]\n\n")


class SearchTest(unittest.IsolatedAsyncioTestCase):
    async def test_fragmented_tool_calls_and_prefix_with_early_single_thinking(self):
        requests = []
        think = Mock()
        lookup = Mock(spec=Search)

        async def search(query):
            think.assert_called_once()
            self.assertEqual(query, "2026 recent games")
            await asyncio.sleep(0.02)  # The normal thinking deadline expires inside the lookup.
            think.assert_called_once()
            return "release 2026-07-01"

        lookup.lookup.side_effect = search
        local = Mock(spec=LocalClient, model="local")
        chat = HybridChat(mode="auto", local=local, cloud=CloudClient("test", "deepseek-chat", search=lookup))

        def handler(request):
            body = json.loads(request.content)
            requests.append(body)
            if len(requests) == 1:
                return sse({"tool_calls": [{"index": 0, "id": "call_a", "function": {
                    "name": "web_search", "arguments": '{"query":"2026 ',
                }}]}, {"tool_calls": [{"index": 0, "function": {"arguments": 'recent games"}'}}]})
            return sse({"content": "它在七月一日发行。"})

        spoken = []

        async def tts(text):
            spoken.append(text)
            await asyncio.sleep(0.015)  # Baseline thinking deadline passes; don't fire again.
            if False:
                yield

        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            with patch("brain.chat_api._cloud_session", return_value=client), patch("brain.speak.THINK_DELAY", 0.01):
                await stream_speak(1, "新游戏何时发布", chat, Mock(stream=tts), None, asyncio.Event(),
                                   lambda: True, Mock(), Mock(), on_thinking=think)
        self.assertEqual(spoken, ["它在七月一日发行。"])
        think.assert_called_once()
        local.stream.assert_not_called()
        first, follow = requests
        self.assertEqual(first["messages"][0], follow["messages"][0])
        self.assertIn("2026", first["messages"][0]["content"])
        self.assertEqual(first["tools"], follow["tools"])
        self.assertEqual(follow["tool_choice"], "none")
        self.assertEqual(follow["messages"][-1], {"role": "tool", "tool_call_id": "call_a",
                                                "content": "release 2026-07-01"})
        self.assertNotIn("call_a", str(chat._messages))

    async def test_see_camera_tool_dispatch_and_prompt(self):
        requests = []
        local = Mock(spec=LocalClient, model="local")

        def handler(request):
            body = json.loads(request.content)
            requests.append(body)
            if len(requests) == 1:
                return sse({"tool_calls": [{"index": 0, "id": "call_v", "function": {
                    "name": "see_camera", "arguments": '{"question":"桌上有什么"}'}}]})
            return sse({"content": "桌上有一只马克杯。"})

        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            with patch("brain.chat_api._cloud_session", return_value=client), \
                    patch("brain.chat_api.vision_available", return_value=True), \
                    patch("brain.cloud_turn.vision_tool.look", AsyncMock(return_value="一个马克杯")) as look:
                chat = HybridChat(mode="auto", local=local, cloud=CloudClient("test", "deepseek-chat"))
                text = [seg async for seg in chat.stream_sentences("桌上有什么")]
        self.assertIn("马克杯", "".join(text))
        look.assert_awaited_once_with("桌上有什么")
        first, follow = requests
        self.assertEqual([t["function"]["name"] for t in first["tools"]],
                         ["see_camera", "set_music_mode", "play_spotify_track",
                          "next_track", "previous_track", "pause_playback",
                          "resume_playback", "set_volume"])
        self.assertIn("see_camera", first["messages"][0]["content"])
        self.assertEqual(follow["tool_choice"], "none")
        self.assertEqual(follow["messages"][-1], {"role": "tool", "tool_call_id": "call_v",
                                                  "content": "一个马克杯"})
        local.stream.assert_not_called()

    async def test_no_tools_without_key_or_when_disabled_and_local_fallback_has_no_prompt(self):
        for enabled, keys, mode in ((True, {}, "auto"), (False, {"TAVILY_API_KEY": "test"}, "auto"),
                                    (True, {"BRAVE_API_KEY": "test"}, "local")):
            with self.subTest(enabled=enabled, keys=bool(keys), mode=mode), patch.dict(
                "os.environ", {"DEEPSEEK_API_KEY": "test", **keys}, clear=True,
            ), patch("brain.chat_api.config", replace(config, web_search_enabled=enabled, llm_mode=mode)):
                chat = make_chat()
                self.addAsyncCleanup(chat.close)
                self.assertIsNone(getattr(chat._cloud, "search", None))
                self.assertNotIn("web_search", chat._messages[0]["content"])

        local = Mock(spec=LocalClient, model="local")

        async def answer(messages):
            self.assertNotIn("web_search", messages[0]["content"])
            yield "这是本地离线回答。"

        local.stream.side_effect = answer
        cloud = CloudClient("test", "deepseek-chat", search=Search("brave", "test"))
        chat = HybridChat(mode="auto", local=local, cloud=cloud)
        async with httpx.AsyncClient(transport=httpx.MockTransport(lambda _: httpx.Response(503))) as client:
            with patch("brain.chat_api._cloud_session", return_value=client), self.assertLogs("brain.chat") as logs:
                self.assertEqual([s async for s in chat.stream_sentences("来个离线回答")], ["这是本地离线回答。"])
        self.assertIn("HTTP 503", logs.output[0])

    def test_search_prompt_and_tool_forbid_stale_failures(self):
        from brain.search import SEARCH_PROMPT, WEB_SEARCH

        self.assertIn("每次涉及实时事实都必须重新搜索", SEARCH_PROMPT)
        self.assertIn("旧结论", SEARCH_PROMPT)
        self.assertIn("每次都要实时查询", cast(dict, WEB_SEARCH["function"])["description"])

    async def test_search_providers_and_5s_timeout(self):
        from brain.search import SEARCH_TIMEOUT
        from config import _float

        self.assertEqual(SEARCH_TIMEOUT, 5.0)
        self.assertEqual(config.web_search_timeout, 5.0)
        with patch.dict("os.environ", {"WEB_SEARCH_TIMEOUT": "2.5"}):
            self.assertEqual(_float("WEB_SEARCH_TIMEOUT", 5.0), 2.5)
        for provider in ("tavily", "brave"):
            with self.subTest(provider=provider):
                def handler(req, provider=provider):
                    if provider == "tavily":
                        self.assertEqual(req.headers.get("Authorization"), "Bearer mock-key")
                        self.assertEqual(json.loads(req.content)["max_results"], 3)
                    else:
                        self.assertEqual(req.headers.get("X-Subscription-Token"), "mock-key")
                        self.assertEqual(req.url.params.get("count"), "3")
                    body = {"results": [{"title": f"title {n}", "url": "https://example.com/" + "u" * 90,
                                         "content": "字" * 900} for n in range(4)]}
                    return httpx.Response(200, json={"web": body} if provider == "brave" else body)

                client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
                with patch("brain.search.httpx.AsyncClient", return_value=client):
                    details = await Search(provider, "mock-key").lookup("recent news")
                self.assertIn("title 2", details)
                self.assertNotIn("title 3", details)
                self.assertLessEqual(len(details), 800)

        async def stuck(_):
            await asyncio.Future()
            return httpx.Response(200)

        client = httpx.AsyncClient(transport=httpx.MockTransport(stuck))
        with patch("brain.search.httpx.AsyncClient", return_value=client), patch("brain.search.SEARCH_TIMEOUT", 0.01):
            self.assertEqual(await asyncio.wait_for(Search("brave", "test").lookup("news"), 1), SEARCH_UNAVAILABLE)

    async def test_no_h2_downgrades_and_safe_error_summary(self):
        from brain.chat_api import _cloud_session

        client = Mock(is_closed=False)
        with patch("brain.chat_api._cloud_http", None), patch("brain.chat_api.find_spec", return_value=None), \
                patch("brain.chat_api.httpx.AsyncClient", return_value=client) as new, self.assertLogs("brain.chat_api"):
            self.assertIs(_cloud_session(), client)
        self.assertFalse(new.call_args.kwargs["http2"])
        response = httpx.Response(403, json={"error": {"message": "invalid sk-secret " + "x" * 220}},
                                  request=httpx.Request("POST", "https://api.deepseek.com"))
        with self.assertRaises(httpx.HTTPStatusError) as status:
            response.raise_for_status()
        output = cloud_error(status.exception)
        self.assertTrue(output.startswith("HTTP 403: invalid [REDACTED]"))
        self.assertLessEqual(len(output), 170)
