import asyncio
from unittest.mock import AsyncMock, Mock

import pytest

from app.console_audio import startup_plan
from app.events import EventBus
from app.state import BridgeRuntime


@pytest.mark.parametrize(("policy", "backend", "offline", "expected"), [
    (None, "local", False, (("voice", "eve_cute"), False)),
    (None, "qwen_live", False, (None, False)),
    ("manual", "local", False, (None, False)),
    ("including_live", "qwen_live", False, (None, True)),
    ("including_live", "qwen_live", True, (None, False)),
])
def test_launch_policy(monkeypatch, policy, backend, offline, expected):
    monkeypatch.setenv("REACHY_VOICE_BACKEND", backend)
    monkeypatch.setenv("REACHY_OFFLINE", "1" if offline else "0")
    if policy is None:
        monkeypatch.delenv("REACHY_CONSOLE_INTERACTION_STARTUP", raising=False)
    else:
        monkeypatch.setenv("REACHY_CONSOLE_INTERACTION_STARTUP", policy)
    assert startup_plan(True) == expected
    assert startup_plan(False) == (None, False)


def test_opted_in_live_waits_for_audio_once_and_does_not_reconnect(monkeypatch):
    monkeypatch.setenv("REACHY_VOICE_BACKEND", "qwen_live")
    monkeypatch.setenv("REACHY_CONSOLE_INTERACTION_STARTUP", "including_live")
    monkeypatch.setenv("REACHY_OFFLINE", "0")

    async def scenario():
        runtime = BridgeRuntime(EventBus(), mac_audio=True)
        runtime.session = Mock(mode=None, reset_audio=AsyncMock(), _factory={})
        runtime._session_launch = Mock(plan=None, cancel_pending=AsyncMock())
        await runtime.update_audio(False)
        assert runtime.start_live_on_audio
        runtime._session_launch.start.assert_not_called()
        await runtime.update_audio(True)
        assert not runtime.start_live_on_audio
        runtime._session_launch.start.assert_called_once_with(
            runtime.session, "voice", "eve_cute", defer_preflight=True)
        await runtime.update_audio(False)
        await runtime.update_audio(True)
        runtime._session_launch.start.assert_called_once()

    asyncio.run(scenario())
