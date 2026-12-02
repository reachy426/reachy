"""Replay a WAV through local or explicitly opted-in Live voice, without hardware."""
import argparse
import asyncio
import json
import os
import sys
import wave
from pathlib import Path
from urllib.parse import urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from scripts.voice_replay import Speaker, load_wav


def elapsed(marks, end, start):
    if end in marks and start in marks:
        return round((marks[end] - marks[start]) * 1000, 1)
    return None


async def measure(run, speaker):
    async with asyncio.timeout(30):
        player = asyncio.create_task(speaker.consume())
        try:
            result = await run
            await player
            return result
        finally:
            player.cancel()
            await asyncio.gather(player, return_exceptions=True)


async def probe(args, pcm, tail_sample, marks, speaker):
    if args.mode == "local":
        from scripts.voice_local import local_models, run_local

        clock = asyncio.get_running_loop().time
        start = clock()
        async with local_models() as models:
            marks["model_load_and_warmup_ms"] = round((clock() - start) * 1000, 1)
            return await measure(run_local(pcm, tail_sample, marks, speaker, models), speaker)

    from scripts.voice_live import run_live

    return await measure(run_live(pcm, tail_sample, marks, speaker,
                                  os.environ["DASHSCOPE_API_KEY"], args.host, args.url), speaker)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--mode", choices=["local", "live"], default="local")
    ap.add_argument("--audio", type=Path, required=True, help="Live: upload only approved, non-sensitive WAVs")
    ap.add_argument("--tail-sample", type=int, help="End of user speech at 16 kHz; defaults to WAV end")
    ap.add_argument("--out-dir", type=Path, default=Path("bench_out"))
    ap.add_argument("--host", default="maas.qianwenaiapi.com")
    ap.add_argument("--url", default="", help="Override Live URL (WSS or localhost test server)")
    args = ap.parse_args()

    if args.mode == "live":
        if not os.environ.get("DASHSCOPE_API_KEY", "").strip():
            print("缺少 DASHSCOPE_API_KEY：未读取录音，未建连。", file=sys.stderr)
            return 2
        url = urlsplit(args.url)
        if args.url and not (url.scheme == "wss" or
                             (url.scheme == "ws" and url.hostname in ("localhost", "127.0.0.1", "::1"))):
            ap.error("Live URL must use WSS unless connecting to a localhost test server")
    try:
        pcm = load_wav(args.audio)
    except (OSError, EOFError, ValueError, wave.Error) as exc:
        ap.error(str(exc))
    tail_sample = args.tail_sample if args.tail_sample is not None else len(pcm) // 2
    if not 0 < tail_sample <= len(pcm) // 2:
        ap.error("tail sample must fall inside the recording")

    marks, result = {}, {}
    speaker = Speaker(marks)
    failure = None
    try:
        result = asyncio.run(probe(args, pcm, tail_sample, marks, speaker))
    except Exception as exc:
        failure = type(exc).__name__  # Do not log server payloads or credentials.
    ok = failure is None and bool(result.get("input_transcript", "").strip()) and "first_sound" in marks
    if args.mode == "live":
        ok = ok and bool(result.get("output_transcript", "").strip())
    args.out_dir.mkdir(parents=True, exist_ok=True)
    reply = args.out_dir / f"{args.mode}_reply_16k.wav"
    if ok:
        speaker.save(reply)
    else:
        reply.unlink(missing_ok=True)
    report = args.out_dir / f"{args.mode}_probe.json"
    metrics = {"first_sound_from_tail_ms": elapsed(marks, "first_sound", "user_tail"),
               "connect_ms": elapsed(marks, "session_updated", "connect_start"),
               "first_pcm_from_tail_ms": elapsed(marks, "first_pcm", "user_tail"),
               "first_downlink_from_tail_ms": elapsed(marks, "first_downlink", "user_tail")}
    report.write_text(json.dumps({"ok": ok, "failure": failure or (None if ok else "missing speech or transcript"),
                                  "tail_sample": tail_sample, "marks": marks, **metrics, **result},
                                 ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"{args.mode}: {'OK' if ok else failure or 'missing speech or transcript'} ({report})")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
