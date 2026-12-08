"""Settings API status, persistence and live effect without hardware or models."""

import asyncio
import os

import pytest
from fastapi.testclient import TestClient

from app.bridge import TOKEN, create_app
from app.session import RobotSession
from brain.tts import TTSConfigurationError
from config import config

HEAD = {"Authorization": f"Bearer {TOKEN}"}


def test_restarting_session_uses_new_mixer_frequency(monkeypatch):
    monkeypatch.setenv("MIXER_HZ", "50")
    app = create_app(fake=True, auto_connect=False)
    with TestClient(app, headers=HEAD) as client:
        client.post("/api/session/start", json={"mode": "walle"}).raise_for_status()

        async def wait_for_mixer(hz):
            async with asyncio.timeout(2):
                while True:
                    session = app.state.runtime.session
                    if session.active and session.fsm and session.fsm.mixer.period == pytest.approx(1 / hz):
                        return
                    await asyncio.sleep(0.005)

        assert client.portal is not None
        client.portal.call(wait_for_mixer, 50)
        response = client.patch("/api/settings", json={
            "values": {"MIXER_HZ": "41"}, "persist": False, "restart": True,
        }).raise_for_status().json()
        client.portal.call(wait_for_mixer, 41)
        assert response["restartQueued"] is True
        assert not response.get("restarted")


def test_tts_speaker_can_be_selected_and_saved(monkeypatch, tmp_path):
    monkeypatch.setenv("TTS_SPEAKER", "Serena")
    path = tmp_path / ".env"
    monkeypatch.setattr("app.settings_store.ENV_PATH", path)
    with TestClient(create_app(fake=True, auto_connect=False), headers=HEAD) as client:
        route = "/api/settings"
        assert client.patch(route, json={"values": {"TTS_SPEAKER": "unknown"}}).status_code == 400
        result = client.patch(route, json={"values": {"TTS_SPEAKER": "Vivian"}}).raise_for_status().json()
        assert result["needsRestart"] == ["tts"]
        assert os.environ["TTS_SPEAKER"] == "Vivian" and "TTS_SPEAKER=Vivian" in path.read_text()
        rows = client.get("/api/catalog/settings").raise_for_status().json()["items"]
        speaker = next(row for row in rows if row["env"] == "TTS_SPEAKER")
        assert speaker["value"] == "Vivian" and len(speaker["choices"]) == 9


def test_failed_restart_preflight_preserves_current_voice_session(monkeypatch):
    monkeypatch.setenv("TTS_MODEL_DIR", "synthetic-working-model")

    def preflight(_, mode):
        if mode == "voice" and os.environ["TTS_MODEL_DIR"] == "synthetic-unavailable-model":
            raise TTSConfigurationError("synthetic configuration failure")

    monkeypatch.setattr(RobotSession, "preflight", preflight)
    app = create_app(fake=True, auto_connect=False)
    with TestClient(app, headers=HEAD) as client:
        async def wait_until(check):
            async with asyncio.timeout(2):
                while not check():
                    await asyncio.sleep(0.005)

        assert client.portal is not None
        client.post("/api/session/start", json={"fx": "none"}).raise_for_status()
        client.portal.call(wait_until, lambda: app.state.runtime.session.active)
        response = client.patch("/api/settings", json={"values": {"TTS_MODEL_DIR": "synthetic-unavailable-model"},
                                                      "persist": False, "restart": True}).raise_for_status()
        assert response.json()["restartQueued"]
        client.portal.call(wait_until, lambda: bool(app.state.runtime.error))
        state = client.get("/api/state").json()
        assert state["error"] == "synthetic configuration failure"
        assert state["session"]["active"] and state["session"]["ttsReady"]


def test_busy_restart_leaves_file_and_running_values_alone(monkeypatch, tmp_path):
    monkeypatch.setenv("MIXER_HZ", "50")
    path = tmp_path / ".env"
    path.write_text("MIXER_HZ=50\n")
    monkeypatch.setattr("app.settings_store.ENV_PATH", path)

    async def pending_start(*args, **kwargs):
        await asyncio.Event().wait()

    monkeypatch.setattr(RobotSession, "start", pending_start)
    with TestClient(create_app(fake=True, auto_connect=False), headers=HEAD) as client:
        client.post("/api/session/start").raise_for_status()
        response = client.patch("/api/settings", json={"values": {"MIXER_HZ": "41"}, "restart": True})
        assert response.status_code == 409 and response.json()["code"] == "session_starting"
        assert os.environ["MIXER_HZ"] == "50"
        assert path.read_text() == "MIXER_HZ=50\n"


def test_failed_write_does_not_apply_live_volume(monkeypatch):
    monkeypatch.setenv("REACHY_OUTPUT_VOLUME", "100")

    def fail(_):
        raise OSError("synthetic disk error")

    monkeypatch.setattr("app.api.patch", fail)
    with TestClient(create_app(fake=True, auto_connect=False), headers=HEAD,
                    raise_server_exceptions=False) as client:
        response = client.patch("/api/settings", json={"values": {"REACHY_OUTPUT_VOLUME": "43"}})
        assert response.status_code == 500
        assert os.environ["REACHY_OUTPUT_VOLUME"] == "100"
        assert response.json()["code"] == "settings_write"


def test_process_settings_require_persistence_and_wait_until_bridge_restart(monkeypatch, tmp_path):
    path = tmp_path / ".env"
    path.write_text("VISION_FPS=5\nDEEPSEEK_API_KEY=synthetic-legacy-key\n")
    current_fps = config.vision_fps
    monkeypatch.setenv("VISION_FPS", "5")
    monkeypatch.setattr("app.settings_store.ENV_PATH", path)
    with TestClient(create_app(fake=True, auto_connect=False), headers=HEAD) as client:
        values = {"VISION_FPS": "9"}
        assert client.patch("/api/settings", json={"values": values, "persist": False}).status_code == 400
        result = client.patch("/api/settings", json={"values": values, "restart": True}).raise_for_status().json()
        assert result["needsRestart"] == ["process"] and not result["restartQueued"]
        assert result["applied"] == [] and result["written"][0]["key"] == "VISION_FPS"
        assert os.environ["VISION_FPS"] == "5" and "VISION_FPS=9" in path.read_text()
        rows = {row["env"]: row for row in client.get("/api/catalog/settings").json()["items"]}
        assert rows["VISION_FPS"]["value"] == 9 and rows["VISION_FPS"]["restart"] == "process"
        assert rows["DEEPSEEK_API_KEY"]["file_value"] is None
        assert config.vision_fps == current_fps
