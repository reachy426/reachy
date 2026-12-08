"""Replay DeepSeek leaking tool markup into the post-search content stream."""

import asyncio
import json
from unittest.mock import AsyncMock, Mock, patch

import httpx
import pytest

from brain.chat import HybridChat
from brain.chat_api import CloudClient, LocalClient
from brain.speak import stream_speak


@pytest.mark.parametrize(("pipes", "calls", "truncated"), [
    ("｜｜", " calls", False),
    ("||", "function_calls", False),
    ("｜｜", " calls", True),
])
def test_dsml_after_search_stays_out_of_text_and_speech(pipes, calls, truncated):
    before, after = "深圳以阴天为主。", "请以当地预报为准。"
    marker = f"{pipes}DSML{pipes}"
    markup = (f'<{marker}{calls}> <{marker} invoke name="web_search"> '
              f'<{marker} parameter name="query" string="true">上海天气')
    if not truncated:
        markup += f"</{marker} parameter> </{marker} invoke> </{marker}{calls}>"
    requests, spoken, visible = [], [], []
    search = Mock(lookup=AsyncMock(return_value="深圳：阴天。"))

    def handler(req):
        requests.append(json.loads(req.content))
        if len(requests) == 1:
            deltas = [{"tool_calls": [{"id": "id1", "function": {
                "name": "web_search", "arguments": '{"query":"深圳天气"}',
            }}]}]
        else:
            deltas = [{"content": text} for text in (before, *markup, "" if truncated else after)]
        events = (f'data: {json.dumps({"choices": [{"delta": delta}]})}\n\n' for delta in deltas)
        return httpx.Response(200, text="".join(events) + "data: [DONE]\n\n")

    async def tts(text):
        spoken.append(text)
        for chunk in ():
            yield chunk

    async def run():
        chat = HybridChat(mode="auto", local=Mock(spec=LocalClient, model="local"),
                          cloud=CloudClient("test", "deepseek-chat", search=search))
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            with patch("brain.chat_api._cloud_session", return_value=client):
                await stream_speak(1, "查深圳和上海天气", chat, Mock(stream=tts), None, asyncio.Event(),
                                   lambda: True, Mock(), Mock(), on_segment=visible.append)

    asyncio.run(run())
    expected = before if truncated else before + after
    assert "".join(visible) == expected
    assert "".join(spoken) == expected
    assert len(requests) == 2 and requests[1]["tool_choice"] == "none"
    search.lookup.assert_awaited_once_with("深圳天气")
