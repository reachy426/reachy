"""RobotSession 生命周期：启动/动作/试听/音乐/急停，全部走假替身。"""

from __future__ import annotations

import asyncio
import threading
import unittest
from unittest.mock import AsyncMock, Mock

import numpy as np

from app import fake
from app.events import EventBus
from app.session import RobotSession


class SessionTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self.bus = EventBus()
        self.mini = fake.FakeMini()
        self.mini.enable_motors()
        self.session = RobotSession(self.mini, self.bus, factories=fake.factories())

    async def asyncTearDown(self) -> None:
        if self.session is not None:
            await self.session.stop()

    async def _running(self) -> None:
        await self.session.start(mode="voice")
        for _ in range(100):
            if self.session.active:
                return
            await asyncio.sleep(0.02)
        self.fail(f"会话未启动：{self.session.last_error}")

    async def test_start_emits_stages_and_reports_snapshot(self) -> None:
        await self._running()
        stages = [row["data"]["stage"] for row in self.bus.since(0)
                  if row["type"] == "stage"]
        self.assertIn("stt_load", stages)
        self.assertIn("session_ready", stages)
        snap = self.session.snapshot()
        self.assertEqual(snap["mode"], "voice")
        self.assertTrue(snap["active"])
        self.assertTrue(snap["ttsReady"])

    async def test_play_validates_library(self) -> None:
        await self._running()
        self.assertTrue(await self.session.play("emotion", "yes1"))
        walle = await self.session.play("walle", "curious")
        self.assertTrue(walle)
        self.assertFalse(await self.session.play("emotion", "no_such_move"))

    async def test_say_uses_tts_and_duplex(self) -> None:
        await self._running()
        self.assertTrue(await self.session.say("你好"))
        self.assertGreater(self.session.duplex.played, 0)

    async def test_fx_preset_and_params(self) -> None:
        await self._running()
        self.assertTrue(self.session.set_fx("clean"))
        self.assertEqual(self.session.snapshot()["fx"], "clean")
        params = self.session.fx_params()
        params["ring_depth"] = 0.5
        self.assertTrue(self.session.set_fx_params(params))
        self.assertAlmostEqual(self.session.fx_params()["ring_depth"], 0.5)

    async def test_music_toggle(self) -> None:
        await self._running()
        result = self.session.music(True, "funk")
        self.assertTrue(result["enabled"])
        self.assertFalse(self.session.music(False)["enabled"])

    async def test_panic_stops_and_homes(self) -> None:
        await self._running()
        homes = self.mini.homes
        await self.session.panic()
        self.assertGreater(self.mini.homes, homes)
        self.assertFalse(self.session.active)
        self.assertIsNone(self.session.mode)

    async def test_stop_joins_supervisor_before_resetting_devices(self) -> None:
        await self._running()
        entered, released = threading.Event(), threading.Event()

        def close_capture():
            entered.set()
            self.assertTrue(released.wait(2))

        capture = Mock(stop=Mock(side_effect=close_capture))
        self.session.fsm.capture = capture
        self.session._stop.set()
        reset = None
        try:
            self.assertTrue(await asyncio.to_thread(entered.wait, 1))
            reset = asyncio.create_task(self.session.reset_audio())
            await asyncio.sleep(0)
            self.assertFalse(reset.done())
        finally:
            released.set()
            if reset is not None:
                await asyncio.wait_for(reset, 1)
        await self.session.stop()
        capture.stop.assert_called_once()
        self.assertFalse(self.session.active)

    async def test_failed_chat_warmup_is_not_reused_by_a_retry(self) -> None:
        entered, release = asyncio.Event(), asyncio.Event()

        async def warmup():
            entered.set()
            await release.wait()
            raise RuntimeError("chat warmup failed")

        cold = Mock(warmup=warmup, close=AsyncMock())
        self.session._factory["chat"] = Mock(side_effect=[cold, fake.FakeLLM()])
        first = asyncio.create_task(self.session.start(fx="none"))
        try:
            await asyncio.wait_for(entered.wait(), 1)
            self.assertIsNone(self.session.llm)
        finally:
            release.set()
            with self.assertRaisesRegex(RuntimeError, "chat warmup failed"):
                await first
        cold.close.assert_awaited_once()
        await self.session.start(fx="none")
        self.assertTrue(self.session.active)

    async def test_actions_require_session(self) -> None:
        self.assertFalse(await self.session.play("emotion", "yes1"))
        self.assertFalse(await self.session.say("你好"))
        self.assertEqual(self.session.snapshot()["state"], "OFF")

    async def test_walle_mode_runs_without_tts(self) -> None:
        await self.session.start(mode="walle")
        for _ in range(100):
            if self.session.active:
                break
            await asyncio.sleep(0.02)
        self.assertTrue(self.session.active)
        self.assertIsNone(self.session.tts)
        self.assertTrue(await self.session.play("walle", "greet"))

    async def test_loop_error_is_reported(self) -> None:
        class Boom(fake.FakeDuplex):
            async def read(self, timeout=None):
                raise RuntimeError("mic gone")

        factories = fake.factories() | {"duplex": Boom}
        session = RobotSession(self.mini, self.bus, factories=factories)
        await session.start(mode="voice")
        for _ in range(200):
            if session.last_error:
                break
            await asyncio.sleep(0.02)
        self.assertIn("mic gone", session.last_error)
        errors = [row for row in self.bus.since(0) if row["type"] == "error"]
        self.assertTrue(errors)
        await session.stop()


class PoseGuardTest(unittest.TestCase):
    def test_limits_are_applied(self) -> None:
        from app.actions import pose_degrees, sanitize_pose

        pose = sanitize_pose({"pitch": 90, "roll": -90, "yaw": 90,
                             "antennaLeft": 500, "antennaRight": -500, "bodyYaw": 90})
        degrees = pose_degrees(pose)
        self.assertLessEqual(abs(degrees["pitch"]) + abs(degrees["roll"]), 24.0)
        self.assertLessEqual(abs(degrees["yaw"]), 30.0)
        self.assertLessEqual(abs(degrees["antennaLeft"]), 120.0)

    def test_rejects_non_numeric(self) -> None:
        from app.actions import ActionError, sanitize_pose

        with self.assertRaises(ActionError):
            sanitize_pose({"pitch": "高"})

    def test_validate_move(self) -> None:
        from app.actions import ActionError, validate_move

        validate_move("emotion", "yes1")
        with self.assertRaises(ActionError):
            validate_move("dance", "yes1")


class FakeAudioTest(unittest.TestCase):
    def test_fake_duplex_reads_silence(self) -> None:
        async def run() -> np.ndarray | None:
            duplex = fake.FakeDuplex()
            duplex.start()
            return await duplex.read(timeout=0.1)

        frame = asyncio.run(run())
        assert frame is not None
        self.assertEqual(frame.size, 480)


if __name__ == "__main__":
    unittest.main()
