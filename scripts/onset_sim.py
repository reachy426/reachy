"""scripts/onset_sim.py — 实时 Kick/Snare 检测器的离线流式仿真。

按真实回调块大小逐块喂**同一个** KickSnareDetector（离线与实时代码路径 100% 一致），
输出事件表、CSV/JSON、每帧耗时统计，可选导出前 N 秒激活/阈值/触发点对比图。

  python scripts/onset_sim.py song.wav --block 512 --csv out.csv --json out.json
  python scripts/onset_sim.py song.mp3 --plot out.png --seconds 15
"""
from __future__ import annotations

import argparse
import csv
import json
import subprocess
import sys
import tempfile
import wave
from importlib import import_module
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import numpy as np

from motion.rt_dsp import KickSnareDetector, OnsetConfig


def _read_wav(path: Path) -> tuple[np.ndarray, int]:
    with wave.open(str(path), "rb") as handle:
        rate, channels, width = (handle.getframerate(), handle.getnchannels(),
                                 handle.getsampwidth())
        raw = handle.readframes(handle.getnframes())
    if width == 2:
        data = np.frombuffer(raw, dtype="<i2").astype(np.float32) / 32768.0
    elif width == 4:
        data = np.frombuffer(raw, dtype="<i4").astype(np.float32) / 2147483648.0
    else:
        raise SystemExit(f"{path.name}: 不支持的位宽 {width * 8}bit")
    return data.reshape(-1, channels), rate


def load_audio(path: Path) -> tuple[np.ndarray, int]:
    """任意音频 → (立体声交错 float32, 采样率)；非 WAV 走 soundfile / afconvert。"""
    if path.suffix.lower() == ".wav":
        try:
            return _read_wav(path)
        except (wave.Error, EOFError):
            pass
    try:
        import soundfile as sf

        data, rate = sf.read(str(path), dtype="float32", always_2d=True)
        return data, int(rate)
    except Exception:  # noqa: BLE001 — 兜底给系统解码器
        tmp = Path(tempfile.mkdtemp()) / "decoded.wav"
        subprocess.run(["afconvert", "-f", "WAVE", "-d", "LEF32", str(path), str(tmp)],
                       check=True, capture_output=True)
        return _read_wav(tmp)


def _resample(mono: np.ndarray, src: int, dst: int) -> np.ndarray:
    if src == dst:
        return mono.astype(np.float32)
    n = max(1, round(mono.size * dst / src))
    out = np.interp(np.arange(n) * (src / dst), np.arange(mono.size), mono)
    return out.astype(np.float32)


def stream(pcm: np.ndarray, cfg: OnsetConfig, block: int):
    """逐块喂同一个检测器；返回 (事件, 每帧耗时 ms)。"""
    detector = KickSnareDetector(cfg)
    detector.enable_trace(True)
    events, costs = [], []
    for start in range(0, pcm.size, block):
        events.extend(detector.feed(pcm[start:start + block]))
        costs.append(detector.last_frame_ms)
    return detector, events, np.asarray(costs)


def _stats(costs: np.ndarray) -> str:
    finite = costs[costs > 0.0]
    if finite.size == 0:
        return "无数据"
    return (f"mean {finite.mean():.3f} ms | p95 {np.percentile(finite, 95):.3f} ms"
            f" | p99 {np.percentile(finite, 99):.3f} ms | max {finite.max():.3f} ms")


def _report(events, block_ms: float, hop_ms: float) -> None:
    kicks = [e for e in events if e.kind == "kick"]
    snares = [e for e in events if e.kind == "snare"]
    print(f"事件总数 {len(events)}（kick {len(kicks)} / snare {len(snares)}）")
    for event in events:
        print(f"  {event.timestamp_ms / 1000:8.3f}s  {event.kind:5s}"
              f"  velocity={event.velocity:.2f}  raw={event.raw_score:7.2f}"
              f"  thr={event.threshold:7.2f}")
    if events:
        span = max(e.timestamp_ms for e in events) / 1000.0
        rate = len(events) / span if span > 0.0 else 0.0
        # 检出时刻 = 峰值帧 + 1 帧前瞻，另加一块缓冲
        print(f"端到端延迟上限 ≈ {block_ms + 2 * hop_ms:.1f} ms"
              f"（{rate:.2f} 事件/秒）")


def _dump(events, csv_path: Path | None, json_path: Path | None) -> None:
    rows = [{"timestamp_ms": round(e.timestamp_ms, 3), "kind": e.kind,
             "velocity": round(e.velocity, 4), "raw_score": round(e.raw_score, 4),
             "threshold": round(e.threshold, 4)} for e in events]
    if csv_path is not None:
        with csv_path.open("w", newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=list(rows[0]) if rows else
                                    ["timestamp_ms", "kind", "velocity", "raw_score",
                                     "threshold"])
            writer.writeheader()
            writer.writerows(rows)
        print(f"已写 CSV：{csv_path}")
    if json_path is not None:
        json_path.write_text(json.dumps(rows, indent=2))
        print(f"已写 JSON：{json_path}")


def _plot(detector, events, seconds: float, path: Path) -> None:
    try:
        matplotlib = import_module("matplotlib")
        matplotlib.use("Agg")
        plt = import_module("matplotlib.pyplot")
    except ImportError:
        print("未安装 matplotlib，跳过出图")
        return
    trace = np.asarray([row for row in (detector.trace or []) if row[0] <= seconds * 1000])
    if trace.size == 0:
        print("无激活轨迹，跳过出图")
        return
    t = trace[:, 0] / 1000.0
    fig, axes = plt.subplots(2, 1, figsize=(12, 6), sharex=True)
    for ax, name, col, thr_col in ((axes[0], "kick", 1, 3), (axes[1], "snare", 2, 4)):
        ax.plot(t, trace[:, col], lw=0.9, label=f"O_{name}")
        ax.plot(t, trace[:, thr_col], lw=0.9, ls="--", label="threshold")
        hits = [e for e in events if e.kind == name and e.timestamp_ms <= seconds * 1000]
        ax.plot([h.timestamp_ms / 1000 for h in hits], [h.raw_score for h in hits], "rx")
        ax.set_ylabel(name)
        ax.legend(loc="upper right", fontsize=8)
    axes[-1].set_xlabel("seconds")
    fig.tight_layout()
    fig.savefig(path, dpi=120)
    print(f"已写图：{path}")


def main() -> None:
    parser = argparse.ArgumentParser(description="Kick/Snare 实时检测器离线流式仿真")
    parser.add_argument("audio", type=Path, help="本地音频（WAV/FLAC/MP3/M4A…）")
    parser.add_argument("--block", type=int, default=512, help="每次喂入的样本数（默认 512）")
    parser.add_argument("--rate", type=int, default=48000, help="目标采样率（默认 48000）")
    parser.add_argument("--hop", type=int, default=256, help="STFT hop（默认 256 = 5.33ms）")
    parser.add_argument("--csv", type=Path, default=None, help="导出事件 CSV")
    parser.add_argument("--json", type=Path, default=None, help="导出事件 JSON")
    parser.add_argument("--plot", type=Path, default=None, help="导出前 N 秒对比图 PNG")
    parser.add_argument("--seconds", type=float, default=15.0, help="出图窗口秒数")
    parser.add_argument("--quiet", action="store_true", help="不逐条打印事件")
    args = parser.parse_args()

    data, src_rate = load_audio(args.audio)
    mono = _resample(data.mean(axis=1), src_rate, args.rate)
    cfg = OnsetConfig(rate=args.rate, hop=args.hop)
    detector, events, costs = stream(mono, cfg, args.block)
    block_ms = args.block / args.rate * 1000.0
    print(f"输入 {args.audio.name}: {mono.size / args.rate:.2f}s @{src_rate}Hz"
          f" → {args.rate}Hz | block={args.block}（{block_ms:.1f}ms）"
          f" hop={args.hop}（{cfg.hop_s * 1000:.2f}ms）")
    hop_ms = cfg.hop_s * 1000.0
    if not args.quiet:
        _report(events, block_ms, hop_ms)
    print(f"每帧 DSP 耗时：{_stats(costs)}")
    finite = costs[costs > 0.0]
    p99 = float(np.percentile(finite, 99)) if finite.size else 0.0
    print(f"P99 {'达标' if p99 < 1.0 else '超标'}（目标 < 1.0 ms/frame，实测 {p99:.3f}）")
    _dump(events, args.csv, args.json)
    if args.plot is not None:
        _plot(detector, events, args.seconds, args.plot)


if __name__ == "__main__":
    main()
