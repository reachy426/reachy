import asyncio
from unittest.mock import AsyncMock, Mock

import pytest
from fastapi.testclient import TestClient

from app import fake
from app.bridge import TOKEN, create_app
from app.session import RobotSession
from app.session_launch import SessionLaunch, SessionStartError
from brain.tts import make_tts, preflight_tts
from main import main


def test_cli_missing_weights_never_connects(monkeypatch, tmp_path, capsys):
    monkeypatch.setenv("TTS_MODEL_SIZE", "1.7b")
    monkeypatch.setenv("TTS_MODEL_DIR", str(tmp_path / "missing-model"))
    connect = Mock()
    monkeypatch.setattr("main.ReachyConnection", connect)
    with pytest.raises(SystemExit) as exc:
        main(["--mode", "voice"])
    assert exc.value.code == 2
    connect.assert_not_called()
    assert "missing-model/config.json" in capsys.readouterr().out


def test_model_path_preflight_reads_current_settings(monkeypatch, tmp_path):
    monkeypatch.setenv("TTS_MODEL_DIR", str(tmp_path))
    config = tmp_path / "config.json"
    config.write_text("{\"model_type\": \"qwen3_tts\"}", encoding="utf-8")
    preflight_tts()


def test_bridge_reports_missing_weights_without_opening_audio(monkeypatch, tmp_path):
    monkeypatch.setenv("TTS_MODEL_DIR", str(tmp_path / "missing-model"))
    app = create_app(fake=True, auto_connect=False)
    opening_audio = Mock()
    app.state.runtime.session = RobotSession(fake.FakeMini(), app.state.bus,
        factories=fake.factories() | {"tts": make_tts, "duplex": opening_audio})
    headers = {"Authorization": f"Bearer {TOKEN}"}
    with TestClient(app) as client:
        res = client.post("/api/session/start", headers=headers, json={"mode": "voice"})
    assert res.status_code == 400
    assert res.json()["code"] == "tts_configuration"
    assert "missing-model/config.json" in res.json()["message"]
    opening_audio.assert_not_called()


def test_launch_blocks_duplicate_then_reports_async_failure():
    async def run():
        fail = asyncio.Event()
        reported = asyncio.Event()
        messages = []

        async def start(*, mode, fx, reload):
            await fail.wait()
            raise RuntimeError("audio initialization failed")

        def report(message):
            messages.append(message)
            reported.set()

        session = Mock(start=AsyncMock(side_effect=start), stop=AsyncMock())
        launcher = SessionLaunch(report)
        launcher.start(session, "voice", "none")
        with pytest.raises(SessionStartError, match="正在启动"):
            launcher.start(session, "voice", "none")
        fail.set()
        await asyncio.wait_for(reported.wait(), 1)
        assert messages == ["RuntimeError: audio initialization failed"]
        session.start.assert_awaited_once()
        session.stop.assert_awaited_once()

    asyncio.run(run())
