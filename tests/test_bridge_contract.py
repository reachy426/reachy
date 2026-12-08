"""bridge HTTP/WS 契约：鉴权、阶段、命令、错误体、事件 seq。"""

from __future__ import annotations

import time
import unittest

from fastapi.testclient import TestClient

from app.bridge import TOKEN, create_app

HEAD = {"Authorization": f"Bearer {TOKEN}"}


def _wait_stage(client: TestClient, want: str, timeout: float = 20.0) -> dict:
    deadline = time.monotonic() + timeout
    last: dict = {}
    while time.monotonic() < deadline:
        last = client.get("/api/state", headers=HEAD).json()
        if last["stage"] == want:
            return last
        time.sleep(0.05)
    raise AssertionError(f"阶段 {want} 超时，停在 {last.get('stage')}: {last.get('error')}")


class BridgeContractTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.ctx = TestClient(create_app(fake=True))
        cls.client = cls.ctx.__enter__()
        _wait_stage(cls.client, "connected")

    @classmethod
    def tearDownClass(cls) -> None:
        cls.ctx.__exit__(None, None, None)

    def test_requires_token(self) -> None:
        self.assertEqual(self.client.get("/api/state").status_code, 401)
        self.assertEqual(self.client.get("/api/health", headers=HEAD).status_code, 200)

    def test_state_shape(self) -> None:
        state = self.client.get("/api/state", headers=HEAD).json()
        self.assertEqual(state["stage"], "connected")
        self.assertIn("limits", state)
        self.assertIn("session", state)
        self.assertTrue(state["fake"])

    def test_monitor_counters_require_auth(self) -> None:
        self.assertEqual(self.client.get("/api/monitor").status_code, 401)
        first = self.client.get("/api/monitor", headers=HEAD).json()
        second = self.client.get("/api/monitor", headers=HEAD).json()
        self.assertGreater(second["peakResidentBytes"], 0)
        self.assertGreaterEqual(second["cpuSeconds"], first["cpuSeconds"])
        self.assertGreater(second["uptimeSeconds"], first["uptimeSeconds"])

    def test_versions_are_authenticated_and_demo_does_not_check_online(self) -> None:
        self.assertEqual(self.client.get("/api/versions").status_code, 401)
        self.assertEqual(self.client.post("/api/versions/check").status_code, 401)
        report = self.client.get("/api/versions", headers=HEAD).json()
        self.assertIsNone(report["daemon"])
        self.assertEqual(report["firmware"], "not_exposed")
        self.assertTrue(report["packages"])
        checked = self.client.post("/api/versions/check", headers=HEAD).json()
        self.assertIn(checked["mode"], ("demo", "offline"))
        self.assertTrue(all(row["latest"] is None for row in checked["packages"]))

    def test_connect_is_idempotent(self) -> None:
        first = self.client.post("/api/session/connect", headers=HEAD).json()
        second = self.client.post("/api/session/connect", headers=HEAD).json()
        self.assertEqual(first["stage"], "connected")
        self.assertEqual(second["stage"], "connected")

    def test_catalog_and_library(self) -> None:
        items = self.client.get("/api/catalog/settings", headers=HEAD).json()["items"]
        self.assertTrue(any(row["env"] == "LLM_MODE" for row in items))
        lib = self.client.get("/api/catalog/library", headers=HEAD).json()
        self.assertTrue(lib["emotions"] and lib["walle"] and lib["music"])

    def test_session_lifecycle_and_actions(self) -> None:
        start = self.client.post("/api/session/start", headers=HEAD, json={"mode": "voice"})
        self.assertEqual(start.status_code, 200)
        deadline = time.monotonic() + 20
        while time.monotonic() < deadline:
            if self.client.get("/api/state", headers=HEAD).json()["session"]["active"]:
                break
            time.sleep(0.05)
        self.assertTrue(self.client.get("/api/state", headers=HEAD).json()["session"]["active"])

        lib = self.client.get("/api/catalog/library", headers=HEAD).json()
        name = lib["emotions"][0]["name"]
        played = self.client.post("/api/actions/play", headers=HEAD,
                                  json={"kind": "emotion", "name": name}).json()
        self.assertTrue(played["ok"])
        said = self.client.post("/api/actions/say", headers=HEAD, json={"text": "你好"}).json()
        self.assertTrue(said["ok"])
        fx = self.client.post("/api/actions/fx", headers=HEAD, json={"preset": "clean"}).json()
        self.assertTrue(fx["ok"])
        music = self.client.post("/api/actions/music", headers=HEAD,
                                 json={"enabled": True}).json()
        self.assertTrue(music["enabled"])
        self.client.post("/api/actions/music", headers=HEAD, json={"enabled": False})
        self.assertTrue(self.client.post("/api/panic", headers=HEAD).json()["ok"])

    def test_unknown_move_rejected(self) -> None:
        response = self.client.post("/api/actions/play", headers=HEAD,
                                    json={"kind": "emotion", "name": "nope"})
        self.assertEqual(response.status_code, 400)
        self.assertIn("message", response.json())

    def test_bad_setting_rejected(self) -> None:
        response = self.client.patch("/api/settings", headers=HEAD,
                                     json={"values": {"VISION_FPS": "999"}, "persist": False})
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json()["code"], "bad_request")

    def test_settings_apply_hot_without_persist(self) -> None:
        response = self.client.patch("/api/settings", headers=HEAD,
                                     json={"values": {"MIXER_HZ": "40"}, "persist": False})
        body = response.json()
        self.assertEqual(body["applied"], ["MIXER_HZ"])
        self.assertIn("session", body["needsRestart"])

    def test_pose_requires_stopped_session(self) -> None:
        self.client.post("/api/actions/music", headers=HEAD, json={"enabled": False})
        self.client.post("/api/session/stop", headers=HEAD)
        pose = self.client.post("/api/actions/pose", headers=HEAD,
                                json={"pitch": 999, "roll": 0, "yaw": 0}).json()
        self.assertTrue(pose["ok"])
        self.assertLessEqual(abs(pose["pose"]["pitch"]), 16.0)

    def test_offline_and_labs(self) -> None:
        self.assertTrue(self.client.post("/api/offline", headers=HEAD,
                                         json={"enabled": True}).json()["offline"])
        labs = self.client.get("/api/labs", headers=HEAD).json()["labs"]
        self.assertTrue(any(row["id"] == "vad" for row in labs))
        blocked = self.client.post("/api/labs/vlm_probe/run", headers=HEAD, json={})
        self.assertEqual(blocked.status_code, 400)
        self.client.post("/api/offline", headers=HEAD, json={"enabled": False})

    def test_events_are_monotonic(self) -> None:
        events = self.client.get("/api/logs", headers=HEAD,
                                 params={"since": 0}).json()["events"]
        seqs = [event["seq"] for event in events]
        self.assertEqual(seqs, sorted(seqs))
        self.assertTrue(any(event["type"] == "stage" for event in events))


if __name__ == "__main__":
    unittest.main()
