"""Single-session Live replay; no device access or background reconnection."""
import asyncio
from contextlib import aclosing

from brain.live import LiveConfig, LiveError, LiveResampler, LiveSession, event_audio
from scripts.voice_replay import replay

INSTRUCTIONS = (
    "你是小瑞，一台陪伴型桌面机器人。用对方的语言回答。先回应对方说的具体内容，不复述问题。"
    "闲聊一两句，语气自然；问原理或细节再展开；只有缺信息时才追问，每次问一个问题。"
)


async def run_live(pcm, tail_sample, marks, speaker, key, host, url):
    clock = asyncio.get_running_loop().time
    session = LiveSession(LiveConfig(key, instructions=INSTRUCTIONS, host=host, url=url))
    marks["connect_start"] = clock()
    info = await session.open()
    marks["session_updated"] = clock()
    marks["model"] = info["session_updated"].get("model")
    marks["voice"] = info["session_updated"].get("voice", session.config.voice)
    sender = asyncio.create_task(replay(pcm, session.send_audio, marks, tail_sample))
    resample = LiveResampler()
    user, reply = [], []
    last_audio = None
    graceful = False
    try:
        async with aclosing(session.events()) as events:
            pending = asyncio.create_task(anext(events))
            try:
                while True:
                    if sender.done():
                        sender.result()
                    await asyncio.wait({pending}, timeout=0.1)
                    if not pending.done():
                        if sender.done() and last_audio is not None and clock() - last_audio >= 1.2:
                            break
                        continue
                    event = pending.result()
                    kind = event["type"]
                    if kind == "session.closed":
                        raise LiveError(f"Session closed early: {event.get('reason')}")
                    if kind == "session.output_audio.delta" and (audio := event_audio(event)):
                        last_audio = clock()
                        marks.setdefault("first_downlink", last_audio)
                        await speaker.write_pcm(resample.feed(audio))
                    elif kind == "session.input_transcript.delta":
                        user.append(event["delta"])
                    elif kind == "session.output_transcript.delta":
                        reply.append(event["delta"])
                    pending = asyncio.create_task(anext(events))
            finally:
                pending.cancel()
                await asyncio.gather(pending, return_exceptions=True)
        await speaker.write_pcm(resample.finish())
        await speaker.finish()
        graceful = True
    finally:
        sender.cancel()
        await asyncio.gather(sender, return_exceptions=True)
        closed = await session.close(graceful)
        marks["billed_seconds"] = closed.get("usage", {}).get("seconds")
    return {"input_transcript": "".join(user), "output_transcript": "".join(reply)}
