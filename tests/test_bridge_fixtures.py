"""把 bridge 的真实响应写成 Swift 侧协议样例，保证两端字段不漂。

生成物落在 `app-macos/Tests/ReachyConsoleTests/Fixtures/`，由 Swift 测试加载。
"""

from __future__ import annotations

import json
import time
import unittest
from pathlib import Path

from fastapi.testclient import TestClient

from app.bridge import TOKEN, create_app

FIXTURES = Path(__file__).resolve().parents[1] / "app-macos/Tests/ReachyConsoleTests/Fixtures"
HEAD = {"Authorization": f"Bearer {TOKEN}"}


class FixtureTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.ctx = TestClient(create_app(fake=True))
        cls.client = cls.ctx.__enter__()
        deadline = time.monotonic() + 20
        while time.monotonic() < deadline:
            state = cls.client.get("/api/state", headers=HEAD).json()
            if state["stage"] == "connected":
                break
            time.sleep(0.05)
        cls.client.post("/api/session/start", headers=HEAD, json={"mode": "voice"})
        deadline = time.monotonic() + 20
        while time.monotonic() < deadline:
            if cls.client.get("/api/state", headers=HEAD).json()["session"]["active"]:
                break
            time.sleep(0.05)

    @classmethod
    def tearDownClass(cls) -> None:
        cls.ctx.__exit__(None, None, None)

    def _dump(self, name: str, payload) -> None:
        FIXTURES.mkdir(parents=True, exist_ok=True)
        path = FIXTURES / f"{name}.json"
        path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        self.assertTrue(path.stat().st_size > 2)

    def test_dump_state(self) -> None:
        self._dump("state", self.client.get("/api/state", headers=HEAD).json())

    def test_dump_settings(self) -> None:
        self._dump("settings", self.client.get("/api/catalog/settings", headers=HEAD).json())

    def test_dump_library(self) -> None:
        self._dump("library", self.client.get("/api/catalog/library", headers=HEAD).json())

    def test_dump_labs(self) -> None:
        self._dump("labs", self.client.get("/api/labs", headers=HEAD).json())

    def test_dump_events(self) -> None:
        self._dump("events", self.client.get("/api/logs", headers=HEAD,
                                             params={"since": 0}).json())

    def test_error_shape_is_documented(self) -> None:
        response = self.client.post("/api/actions/play", headers=HEAD,
                                    json={"kind": "emotion", "name": "nope"})
        self._dump("error", response.json())
        self.assertEqual(set(response.json()), {"code", "message"})


if __name__ == "__main__":
    unittest.main()
