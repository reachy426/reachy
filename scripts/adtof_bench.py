"""scripts/adtof_bench.py — ADTOF 预训练 Frame_RNN 的同台基准：离线上限 + 流式滑窗。

两种口径、同一套 ±30ms 匹配（复用 eval_drums.score）：
  离线：整轨前向 → 官方峰值门限，代表模型上限；
  流式：历史窗 W 帧 + 前瞻 A 帧，ONNX Runtime 单线程跑（BiGRU 完整保留，
        不做任何权重裁剪），每 S 帧推理一次并吐出一段输出。

  python scripts/adtof_bench.py --stems ~/Desktop/stems_edm --lookaheads 2,4,6
  python scripts/adtof_bench.py --sweep --json out.json     # edm/rock/funk × ±backing
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import adtof_support as AD
import eval_drums as ED
import numpy as np

FPS = AD.FPS
ONNX_DEFAULT = Path.home() / "Desktop" / "adtof_frame_rnn_w206.onnx"
GENRES = ("edm", "rock", "funk")


def _to_44k(pcm: np.ndarray, rate: int = ED.RATE) -> np.ndarray:
    if rate == AD.SR:
        return pcm.astype(np.float32)
    count = max(1, round(pcm.size * AD.SR / rate))
    return np.interp(np.arange(count) * (rate / AD.SR), np.arange(pcm.size), pcm).astype(np.float32)


def _hits(peaks: dict[str, list[float]]) -> list[tuple]:
    return [(name, t, 1.0) for name, times in peaks.items()
            if name in ED.CLASSES for t in times]


def offline(pcm: np.ndarray, truth: dict, model, processor) -> dict:
    feats = AD.features(_to_44k(pcm), processor)
    t0 = time.perf_counter()
    acts = AD.activations(model, feats)
    cost = (time.perf_counter() - t0) * 1000.0
    rep = ED.score(_hits(AD.pick_peaks(acts)), truth)
    rep["frame_ms"] = round(cost / max(1, acts.shape[0]), 3)
    return rep


def streaming(pcm: np.ndarray, truth: dict, runner, processor, *, window: int,
              lookahead: int, step: int = 1) -> dict:
    feats = AD.features(_to_44k(pcm), processor)
    total = feats.shape[0]
    acts = np.zeros((total, len(AD.CLASSES_5)), dtype=np.float32)
    emitted = np.zeros(total, dtype=bool)
    costs: list[float] = []
    for t in range(window - 1, total):
        if (t - (window - 1)) % step:
            continue
        out = runner.run(feats[t - window + 1:t + 1])
        costs.append(0.0)
        start = max(0, t - lookahead - step + 1)
        for frame in range(start, t - lookahead + 1):
            pos = window - 1 - (t - frame)
            if 0 <= pos < window:
                acts[frame] = out[pos]
                emitted[frame] = True
    peaks = AD.pick_peaks(np.where(emitted[:, None], acts, 0.0))
    rep = ED.score(_hits(peaks), truth)
    latency_ms = round((lookahead + step) * 1000.0 / FPS, 1)
    rep["latency_ms_end2end"] = latency_ms
    return rep


def _line(tag: str, rep: dict) -> str:
    c = rep["classes"]
    return (f"{tag:34s} kick {c['kick']['f1']:.3f} | snare {c['snare']['f1']:.3f} | "
            f"tom {c['tom']['f1']:.3f} | hat {c['hat']['f1']:.3f} | "
            f"FP {rep['false_rate']:.3f}")


def bench_dir(folder: Path, model, processor, runner, *, lookaheads: list[int],
              window: int, step: int, backing: bool = True) -> dict:
    pcm, truth, _bpm = ED._load_stem_dir(folder, backing=backing)
    out = {"offline": offline(pcm, truth, model, processor)}
    print(_line(f"{folder.name} +{'backing' if backing else 'dry'} 离线", out["offline"]))
    for look in lookaheads:
        rep = streaming(pcm, truth, runner, processor, window=window,
                        lookahead=look, step=step)
        out[f"stream_A{look}_S{step}"] = rep
        print(_line(f"  流式 W{window} A{look} S{step} "
                    f"延迟{rep['latency_ms_end2end']:.0f}ms", rep))
    return out


def main() -> None:
    parser = argparse.ArgumentParser(description="ADTOF 同台基准（离线 + 流式滑窗）")
    parser.add_argument("--stems", type=Path, default=None)
    parser.add_argument("--sweep", action="store_true", help="edm/rock/funk × ±backing")
    parser.add_argument("--window", type=int, default=206, help="历史窗帧数（206=2.06s）")
    parser.add_argument("--lookaheads", default="2,4,6", help="前瞻帧数，逗号分隔")
    parser.add_argument("--step", type=int, default=1, help="每 S 帧推理一次")
    parser.add_argument("--onnx", type=Path, default=ONNX_DEFAULT)
    parser.add_argument("--json", type=Path, default=None)
    args = parser.parse_args()
    looks = [int(x) for x in args.lookaheads.split(",") if x.strip()]
    model, processor = AD.load_model()
    if not args.onnx.exists():
        AD.export_onnx(model, args.onnx, frames=args.window)
    runner = AD.OnnxRunner(args.onnx)
    probe = np.zeros((args.window, processor.n_bins, 1), dtype=np.float32)
    n = 30
    t0 = time.perf_counter()
    for _ in range(n):
        runner.run(probe)
    infer_ms = (time.perf_counter() - t0) * 1000.0 / n
    cpu = infer_ms / (args.step * 1000.0 / FPS)
    print(f"ONNX {args.onnx.name} 体积 {args.onnx.stat().st_size / 1e6:.2f} MB | "
          f"单窗 {args.window} 帧推理 {infer_ms:.2f} ms（单线程） | "
          f"每 {args.step} 帧一次 → CPU {cpu * 100:.0f}% 单核")
    results: dict = {"onnx": str(args.onnx), "onnx_mb": round(args.onnx.stat().st_size / 1e6, 2),
                     "infer_ms": round(infer_ms, 2), "window": args.window,
                     "step": args.step, "cpu_frac": round(cpu, 3), "stems": {}}
    if args.stems is not None:
        results["stems"][args.stems.name] = bench_dir(
            args.stems, model, processor, runner, lookaheads=looks,
            window=args.window, step=args.step)
    if args.sweep:
        for genre in GENRES:
            for backing in (True, False):
                folder = Path.home() / "Desktop" / f"stems_{genre}"
                if not folder.exists():
                    continue
                key = f"{genre}{'+' if backing else '-'}"
                results["stems"][key] = bench_dir(
                    folder, model, processor, runner, lookaheads=looks,
                    window=args.window, step=args.step, backing=backing)
    if args.json is not None:
        args.json.write_text(json.dumps(results, indent=2, ensure_ascii=False))
        print(f"\n已写 JSON：{args.json}")


if __name__ == "__main__":
    main()
