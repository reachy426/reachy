"""scripts/bench_streaming.py — 句内流式 TTS 一次性验收。

一次运行完成三个子项并保存录音、事件时间戳、结果表：
  raw     全速合成（不播放），测原始「生成耗时÷音频时长」
  stream  实时节奏播放，证句内流式（首声早于末块生成）+ 播放欠载
  barge   播放 N 秒后模拟插话打断，测软件停声延迟

扬声器实际首声与插话→旧声停止，请用独立麦克风（手机/另一台电脑）核验；
本脚本的扬声器首声是软件回调估算。用法：
  软件估算:  python scripts/bench_streaming.py
  真机+插话: python scripts/bench_streaming.py --device --barge-after 4.0
"""
import argparse
import asyncio
import csv
import json
import os
import time
import wave
from contextlib import aclosing

import numpy as np

from brain.qwen3_tts import Qwen3TTS, SAMPLE_RATE

LONG_TEXT = ("今天天气很好我们一起去公园散步然后找个安静的地方坐下来"
             "聊聊最近发生的有趣事情顺便分享一些彼此的想法和感受")  # ~10s，无中间标点


def _save_wav(path: str, pcm: np.ndarray, sr: int = SAMPLE_RATE) -> None:
    pcm = np.asarray(pcm, dtype=np.float32)
    if pcm.size:
        pcm = np.clip(pcm, -1.0, 1.0)
    with wave.open(path, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(sr)
        w.writeframes((pcm * 32767.0).astype(np.int16).tobytes())


async def _run(tts, text: str, device, barge_after: float | None, pace: bool) -> tuple[dict, np.ndarray, np.ndarray]:
    """pace=True 实时节奏播放（测流式/欠载/插话）；pace=False 全速合成（测原始生成速度）。"""
    r = {"text_len": len(text), "barge_after": barge_after, "chunks": 0, "pace": pace,
         "speaker_ts_source": "callback_estimate" if (device and pace) else "software"}
    played: list[np.ndarray] = []
    mic_buf: list[np.ndarray] = []
    first = True
    next_t = 0.0
    r["t_text_received"] = time.monotonic()
    r["wall_text_received"] = time.time()

    mic_task = sound_task = None
    if device and pace:
        async def _mic():
            while True:
                f = await device.read(timeout=0.05)
                if f is not None:
                    mic_buf.append(f)
        async def _sound():
            while not device.is_playing:
                await asyncio.sleep(0.005)
            r["t_speaker_first_sound"] = time.monotonic()
            r["wall_speaker_first_sound"] = time.time()
        mic_task = asyncio.create_task(_mic())
        sound_task = asyncio.create_task(_sound())

    async with aclosing(tts.stream(text)) as chunks:
        async for chunk in chunks:
            now = time.monotonic()
            r["t_last_pcm"] = now
            r["wall_last_pcm"] = time.time()
            r["chunks"] += 1
            if first:
                first = False
                r["t_first_pcm"] = now
                r["wall_first_pcm"] = time.time()
                r["t_speaker_first_sound"] = now  # 软件估算；真机由回调覆盖
                r["wall_speaker_first_sound"] = time.time()
                next_t = now
            if pace and now < next_t:  # 实时节奏消费，触发有界缓冲背压
                await asyncio.sleep(next_t - now)
            played.append(chunk)
            if device and pace:
                await device.write(chunk)
            if pace:
                next_t += chunk.size / SAMPLE_RATE
                if barge_after and (time.monotonic() - r["t_first_pcm"]) >= barge_after:
                    r["barge_t"] = time.monotonic()
                    r["wall_barge_t"] = time.time()
                    if device:
                        device.clear_spk()
                    break
    r["t_done"] = time.monotonic()
    if barge_after:
        r["barge_stop_t"] = time.monotonic()
        r["barge_stop_latency"] = r["barge_stop_t"] - r["barge_t"]

    for t in (mic_task, sound_task):
        if t:
            t.cancel()
            await asyncio.gather(t, return_exceptions=True)

    pcm = np.concatenate(played) if played else np.zeros(0, dtype=np.float32)
    mic = np.concatenate(mic_buf) if mic_buf else np.zeros(0, dtype=np.float32)
    r["audio_samples"] = int(pcm.size)
    r["audio_duration"] = pcm.size / SAMPLE_RATE
    r["first_pcm_latency"] = r["t_first_pcm"] - r["t_text_received"]
    r["gen_duration"] = r["t_last_pcm"] - r["t_text_received"]
    r["gen_audio_ratio"] = r["gen_duration"] / r["audio_duration"] if r["audio_duration"] else 0.0
    r["streaming_proven"] = bool(r["t_speaker_first_sound"] < r["t_last_pcm"])
    if device:
        r["underruns"] = device.underruns
    return r, pcm, mic


def _write_table(path: str, rows: list[dict]) -> None:
    cols = ["run", "text_len", "t_text_received", "t_first_pcm", "t_speaker_first_sound",
            "t_last_pcm", "t_done", "first_pcm_latency", "gen_duration", "audio_duration",
            "gen_audio_ratio", "streaming_proven", "underruns", "barge_stop_latency",
            "speaker_ts_source"]
    with open(path, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=cols, extrasaction="ignore")
        w.writeheader()
        for row in rows:
            w.writerow(row)


async def _main(args) -> None:
    os.makedirs(args.outdir, exist_ok=True)
    t_load = time.monotonic()
    tts = Qwen3TTS()
    model_load = time.monotonic() - t_load
    device = None
    if args.device:
        from robot.audio import DuplexAudio
        device = DuplexAudio()
        device.start()
    try:
        rows = []
        raw, pcm_raw, _ = await _run(tts, args.text, None, None, pace=False)
        raw["run"] = "raw"
        raw["model_load_s"] = model_load
        rows.append(raw)
        _save_wav(os.path.join(args.outdir, "recording_tts.wav"), pcm_raw)

        stream, pcm_s, mic_s = await _run(tts, args.text, device, None, pace=True)
        stream["run"] = "stream"
        rows.append(stream)
        _save_wav(os.path.join(args.outdir, "recording_tts_playback.wav"), pcm_s)
        if device:
            _save_wav(os.path.join(args.outdir, "recording_mic.wav"), mic_s)

        if args.barge_after is not None:
            barge, pcm_b, mic_b = await _run(tts, args.text, device, args.barge_after, pace=True)
            barge["run"] = "barge_in"
            rows.append(barge)
            _save_wav(os.path.join(args.outdir, "recording_tts_barge.wav"), pcm_b)
            if device:
                _save_wav(os.path.join(args.outdir, "recording_mic_barge.wav"), mic_b)

        events = {"model_load_s": model_load, "runs": rows}
        with open(os.path.join(args.outdir, "events.json"), "w") as f:
            json.dump(events, f, ensure_ascii=False, indent=2)
        _write_table(os.path.join(args.outdir, "results.csv"), rows)
        print(json.dumps({"outdir": args.outdir, "model_load_s": round(model_load, 2),
                          "runs": rows}, ensure_ascii=False, indent=2), flush=True)
    finally:
        if device:
            device.stop()


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--text", default=LONG_TEXT)
    ap.add_argument("--device", action="store_true", help="真机 DuplexAudio（麦克风+机载扬声器）")
    ap.add_argument("--barge-after", type=float, default=None, help="播放 N 秒后模拟插话打断")
    ap.add_argument("--outdir", default="bench_out")
    asyncio.run(_main(ap.parse_args()))


if __name__ == "__main__":
    main()
