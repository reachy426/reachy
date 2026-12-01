"""scripts/bench_voice.py — 千问 Live 打通探针（一次运行 = 一条连接）。

本轮只验证 Live 链路，本地回放要等 A/B 阶段接入，因此必须显式 --mode live，
且启动时先查 DASHSCOPE_API_KEY：缺 Key 在读取录音和建连之前退出。
只接受指定 WAV（16 kHz / 16 bit / 单声道）；不开麦克风、相机和机器人动作。
正常流程发 session.close；超时或异常直接关连接，不自动重试。
产出（不提交）：bench_out/live_reply_24k.wav、bench_out/live_probe.json。

用法：
  DASHSCOPE_API_KEY=sk-xxx python scripts/bench_voice.py --mode live \
      --audio bench_out/recording_mic.wav
  换域名/入口：--host ap-southeast-1.maas.qwencloudapi.com
"""
import argparse
import asyncio
import json
import os
import sys
import time
import wave
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))  # 支持 python scripts/bench_voice.py

from brain.live import (
    IN_RATE,
    LiveConfig,
    LiveError,
    LiveSession,
    OUT_RATE,
    event_audio,
    resample_24k_to_16k,
)

INSTRUCTIONS = (
    "你是小瑞，一台陪伴型桌面机器人。用和对方相同的语言回答：对方说中文就用中文，"
    "对方说英文就用英文。先直接回应对方说的具体内容，不要复述问题；日常闲聊用一两句话"
    "回应，语气自然，可以带一点情绪；对方问原理或细节时再展开解释；只有确实缺信息时才"
    "追问，一次只问一个问题。不要说自己是语言模型或助手。"
)


def load_wav(path: Path) -> bytes:
    with wave.open(str(path), "rb") as wf:
        if (wf.getnchannels(), wf.getsampwidth(), wf.getframerate()) != (1, 2, IN_RATE):
            raise SystemExit(
                f"{path} 需为 16 kHz/16 bit/单声道，实际 "
                f"{wf.getframerate()} Hz/{wf.getsampwidth() * 8} bit/{wf.getnchannels()} ch"
            )
        return wf.readframes(wf.getnframes())


async def stream(session: LiveSession, pcm: bytes, chunk_ms: int, marks: dict) -> None:
    """按 chunk_ms 实时节奏发送，发完补一段静音让服务端断句。"""
    step = IN_RATE * chunk_ms // 1000 * 2
    next_at = marks["t_stream_start"] = time.monotonic()
    for offset in range(0, len(pcm), step):
        await session.send_audio(pcm[offset:offset + step])
        marks["chunks_sent"] += 1
        next_at += chunk_ms / 1000
        delay = next_at - time.monotonic()
        if delay > 0:
            await asyncio.sleep(delay)
    marks["input_end"] = time.monotonic()


async def collect(session: LiveSession, marks: dict, stop_silence: float) -> dict:
    """收事件直到：已收到音频且静音超过 stop_silence，或服务端关会话。"""
    audio = bytearray()
    transcript: list[str] = []
    last_audio = 0.0
    events: dict[str, int] = {}
    agen = session.events()
    while True:
        try:
            event = await asyncio.wait_for(agen.__anext__(), timeout=0.5)
        except asyncio.TimeoutError:
            if audio and time.monotonic() - last_audio >= stop_silence:
                break
            continue
        except StopAsyncIteration:
            break
        kind = event.get("type", "?")
        events[kind] = events.get(kind, 0) + 1
        now = time.monotonic()
        if kind == "session.output_audio.delta":
            pcm = event_audio(event)
            if pcm:
                if not audio:
                    marks["first_audio"] = now
                audio += pcm
                last_audio = now
        elif kind == "session.output_transcript.delta":
            marks.setdefault("first_transcript", now)
            transcript.append(event.get("delta", ""))
        elif kind == "session.input_transcript.delta":
            marks.setdefault("first_input_transcript", now)
            transcript.append(f"[用户] {event.get('delta', '')}")
        elif kind == "session.usage.updated":
            marks["billed_seconds"] = event.get("usage", {}).get("seconds")
        elif kind == "session.closed":
            marks["close_reason"] = event.get("reason")
            break
    await agen.aclose()
    return {"pcm": bytes(audio), "transcript": "".join(transcript), "events": events}


def write_report(marks: dict, result: dict, out_dir: Path) -> dict:
    reply = result["pcm"]
    out_dir.mkdir(parents=True, exist_ok=True)
    if reply:
        with wave.open(str(out_dir / "live_reply_24k.wav"), "wb") as wf:
            wf.setparams((1, 2, OUT_RATE, 0, "NONE", "not compressed"))
            wf.writeframes(reply)
        with wave.open(str(out_dir / "live_reply_16k.wav"), "wb") as wf:
            wf.setparams((1, 2, IN_RATE, 0, "NONE", "not compressed"))
            wf.writeframes(resample_24k_to_16k(reply))
    report = {
        "model": marks["model"],
        "voice": marks["voice"],
        "audio_in_s": round(marks["input_bytes"] / (IN_RATE * 2), 3),
        "reply_s": round(len(reply) / (OUT_RATE * 2), 3),
        "session_updated_ms": _ms(marks, "t_update", "t_connect"),
        "first_audio_ms": _ms(marks, "first_audio", _first_audio_base(marks)),
        "input_transcript": result["transcript"],
        "event_counts": result["events"],
        "billed_seconds": marks.get("billed_seconds"),
        "close_reason": marks.get("close_reason"),
    }
    (out_dir / "live_probe.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return report


def _first_audio_base(marks: dict) -> str:
    """早于上传结束就开口（边发边答）时，以开始上传为基准，避免负值。"""
    first = marks.get("first_audio")
    if first is not None and first < marks.get("input_end", first):
        return "t_stream_start"
    return "input_end"


def _ms(marks: dict, end: str, start: str) -> float | None:
    if end not in marks or start not in marks:
        return None
    return round((marks[end] - marks[start]) * 1000, 1)


async def run(args: argparse.Namespace, pcm: bytes, marks: dict) -> dict:
    cfg = LiveConfig(
        api_key=os.environ["DASHSCOPE_API_KEY"],
        model=args.model,
        voice=args.voice,
        instructions=INSTRUCTIONS,
        host=args.host,
        entry=args.entry,
        url=args.url,
    )
    marks.update(model=cfg.model, voice=cfg.voice, input_bytes=len(pcm), chunks_sent=0)
    session = LiveSession(cfg)
    marks["t_connect"] = time.monotonic()
    await session.open()
    marks["t_update"] = time.monotonic()
    print(f"会话就绪：{session.info['session_updated'].get('id')}")
    try:
        sender = asyncio.create_task(stream(session, pcm, args.chunk_ms, marks))
        try:
            result = await collect(session, marks, args.stop_silence)
            await sender
        except BaseException:
            sender.cancel()
            raise
    finally:
        await session.close()
    return result


def main() -> int:
    ap = argparse.ArgumentParser(description="千问 Live 打通探针（单连接，不重试）")
    ap.add_argument("--mode", required=True, choices=["live"],
                    help="本轮只实现 live；local 在 A/B 阶段加入")
    ap.add_argument("--audio", default="bench_out/recording_mic.wav")
    ap.add_argument("--out-dir", default="bench_out")
    ap.add_argument("--host", default="cn-beijing.maas.qwencloudapi.com")
    ap.add_argument("--url", default="", help="直连 URL（本地假服务端/私有域名）")
    ap.add_argument("--entry", default="qwen-audio-3.1-live")
    ap.add_argument("--model", default="qwen-audio-4.0-realtime-preview")
    ap.add_argument("--voice", default="yunshu")
    ap.add_argument("--chunk-ms", type=int, default=30)
    ap.add_argument("--stop-silence", type=float, default=1.2)
    ap.add_argument("--timeout", type=float, default=30.0)
    args = ap.parse_args()

    if not os.environ.get("DASHSCOPE_API_KEY"):
        print("缺少 DASHSCOPE_API_KEY：未读取录音，未建连。", file=sys.stderr)
        return 2
    pcm = load_wav(Path(args.audio))
    marks: dict = {}
    try:
        result = asyncio.run(asyncio.wait_for(run(args, pcm, marks), timeout=args.timeout))
    except (LiveError, asyncio.TimeoutError) as exc:
        print(f"失败：{type(exc).__name__}: {exc}", file=sys.stderr)
        print(json.dumps(marks, default=str, ensure_ascii=False), file=sys.stderr)
        return 1

    report = write_report(marks, result, Path(args.out_dir))
    print(json.dumps(report, ensure_ascii=False, indent=2))
    ok = bool(result["pcm"]) and "[用户]" in report["input_transcript"]
    print("打通：" if ok else "未打通：缺少下行音频或用户字幕")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
