import asyncio

from app.events import EventBus
from app.fake import FakeDuplex, factories
from app.session import RobotSession


def test_typed_turn_replies_without_starting_microphone(monkeypatch):
    monkeypatch.setenv("REACHY_VOICE_BACKEND", "local")
    monkeypatch.setattr("brain.turn.append_turn", lambda *_: None)

    async def run():
        played = asyncio.Event()

        class OutputOnly(FakeDuplex):
            capture_enabled = False

            async def read(self, timeout=None):
                raise AssertionError("Typed dialogue opened microphone input")

            async def write(self, chunk):
                await super().write(chunk)
                played.set()

        bus = EventBus()
        session = RobotSession(None, bus, factories=factories())
        session.set_muted(True)
        async with asyncio.timeout(3):
            await session.start(duplex=OutputOnly())
            try:
                assert session.duplex is not None and session.duplex.muted
                assert session.stt is None
                assert session.submit_text("现在几点？")
                await played.wait()
                assert any(e["data"].get("text", "").startswith("现在是")
                           for e in bus.since(0) if e["type"] == "dialogue" and e["data"]["phase"] == "caption")
            finally:
                await session.stop()

    asyncio.run(run())
