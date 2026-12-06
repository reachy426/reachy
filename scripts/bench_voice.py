"""Replay a WAV through local or explicitly opted-in Live voice, without hardware."""
import argparse
import asyncio
import json
import math
import os
import sys
import wave
from pathlib import Path
from urllib.parse import urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from scripts.voice_replay import Speaker, load_wav

METRICS = ("stt_ms", "ttft_ms", "e2e_first_sound_ms")


def elapsed(marks, end, start):
    if end in marks and start in marks:
        return round((marks[end] - marks[start]) * 1000, 1)
    return None


def percentile(values, q):
    vals = sorted(v for v in values if v is not None)
    if not vals:
        return None
    return vals[min(len(vals), max(1, math.ceil(q / 100 * len(vals)))) - 1]


def run_metrics(marks):
    return {"stt_ms": elapsed(marks, "stt_done", "endpoint"),
            "ttft_ms": elapsed(marks, "first_token", "stt_done"),
            "e2e_first_sound_ms": elapsed(marks, "first_sound", "user_tail"),
            "engine": marks.get("engine")}


def summarize(rows):
    return {key: {"p50": percentile([r[key] for r in rows], 50),
                  "p95": percentile([r[key] for r in rows], 95)} for key in METRICS}


async def measure(run, speaker):
    async with asyncio.timeout(60):
        player = asyncio.create_task(speaker.consume())
        try:
            result = await run
            await player
            return result
        finally:
            player.cancel()
            await asyncio.gather(player, return_exceptions=True)


async def probe_local(pcm, tail_sample, speaker, llm_mode, runs):
    from scripts.voice_local import local_models, run_local

    rows, last = [], None
    async with local_models(llm_mode) as models:
        for _ in range(runs):
            marks = {}
            last = Speaker(marks)
            result = await measure(run_local(pcm, tail_sample, marks, last, models), last)
            marks["stt_text"] = result.get("input_transcript", "")
            marks["spoken"] = result.get("output_transcript", "")
            rows.append({"marks": marks, **run_metrics(marks)})
    return rows, last


async def probe_live(args, pcm, tail_sample, marks, speaker):
    from scripts.voice_live import run_live

    return await measure(run_live(pcm, tail_sample, marks, speaker,
                                  os.environ["DASHSCOPE_API_KEY"], args.host, args.url), speaker)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--mode", choices=["local", "live"], default="local")
    ap.add_argument("--llm-mode", choices=["cloud", "local"], default="local",
                    help="Local chain brain: DeepSeek cloud or mlx_lm.server")
    ap.add_argument("--runs", type=int, default=3, help="Local mode repetitions for P50/P95")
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
    if args.runs < 1:
        ap.error("--runs must be >= 1")
    try:
        pcm = load_wav(args.audio)
    except (OSError, EOFError, ValueError, wave.Error) as exc:
        ap.error(str(exc))
    tail_sample = args.tail_sample if args.tail_sample is not None else len(pcm) // 2
    if not 0 < tail_sample <= len(pcm) // 2:
        ap.error("tail sample must fall inside the recording")

    args.out_dir.mkdir(parents=True, exist_ok=True)
    failure = None
    rows: list[dict] = []
    result, speaker, metrics = {}, None, {}
    try:
        if args.mode == "live":
            marks = {}
            speaker = Speaker(marks)
            result = asyncio.run(probe_live(args, pcm, tail_sample, marks, speaker))
            metrics = {"first_sound_from_tail_ms": elapsed(marks, "first_sound", "user_tail"),
                       "connect_ms": elapsed(marks, "session_updated", "connect_start"),
                       "first_pcm_from_tail_ms": elapsed(marks, "first_pcm", "user_tail"),
                       "first_downlink_from_tail_ms": elapsed(marks, "first_downlink", "user_tail")}
            rows = [{"marks": marks, **run_metrics(marks)}]
        else:
            rows, speaker = asyncio.run(probe_local(pcm, tail_sample, None, args.llm_mode, args.runs))
            last = rows[-1]
            result = {"input_transcript": str(last["marks"].get("stt_text", "")),
                      "output_transcript": str(last["marks"].get("spoken", "")),
                      "engine": last["engine"], "model": last["marks"].get("model", "")}
    except Exception as exc:  # noqa: BLE001
        failure = type(exc).__name__  # Do not log server payloads or credentials.

    ok = failure is None and bool(rows) and all(
        row["e2e_first_sound_ms"] is not None and row["stt_ms"] is not None for row in rows)
    stem = f"{args.mode if args.mode == 'live' else args.llm_mode}"
    reply = args.out_dir / f"{stem}_reply_16k.wav"
    if ok and speaker is not None:
        speaker.save(reply)
    else:
        reply.unlink(missing_ok=True)
    payload = {"ok": ok, "failure": failure or (None if ok else "no first sound / no STT timing"),
               "mode": args.mode, "llm_mode": args.llm_mode, "runs": len(rows),
               "tail_sample": tail_sample, "summary": summarize(rows),
               "detail": [{k: v for k, v in row.items() if k != "marks"} for row in rows],
               "marks": rows[-1]["marks"] if rows else {}, **metrics, **result}
    report = args.out_dir / f"probe_{stem}.json"
    report.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"{stem}: {'OK' if ok else failure or 'no speech'} {payload['summary']} ({report})")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
