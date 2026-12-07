"""scripts/eval_drums.py — 离线鼓件评测：F1@±30ms、未匹配 FP、velocity r、延迟。

  python scripts/eval_drums.py --stems DIR --engine v2|rt|adtof|both [--no-backing] [--json]
"""
from __future__ import annotations

import argparse
import json
import math
import sys
import wave
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import numpy as np
from drum_eval_backends import run as run_engine
from drum_synth import CLASSES, RATE, synth

from motion.safety import soft_knee, stewart_clamp
from music.budget import BUDGET

FRAME, TOL = 160, 0.030
TARGET = {"kick": 0.85, "snare": 0.78, "tom": 0.65, "hat": 0.72}
MAX_FALSE = 0.08  # 真实未匹配误报上限

def _read_wav(path: Path) -> np.ndarray:
    with wave.open(str(path), "rb") as handle:
        frames = handle.readframes(handle.getnframes())
        channels, width = handle.getnchannels(), handle.getsampwidth()
        rate = handle.getframerate()
    if width != 2:
        raise SystemExit(f"{path.name} 需要 16-bit PCM")
    data = np.frombuffer(frames, dtype="<i2").astype(np.float32) / 32768.0
    if channels > 1:
        data = data.reshape(-1, channels).mean(axis=1)
    if rate != RATE:  # 线性重采样到 16k：xp 是源采样位置（秒×16k），不是 rate/RATE
        n_out = max(1, round(data.size * RATE / rate))
        data = np.interp(np.arange(n_out) * rate / RATE, np.arange(data.size), data)
    return data.astype(np.float32)

def _load_stem_dir(folder: Path, *, backing: bool = True):
    """真实分轨：<鼓件>.wav 混音 + 可选 backing.wav 干扰 + 可选 drums.mid 真值。

    真值优先级：drums.mid（GM 映射，精确）> <鼓件>.txt（手工标注）。
    backing.wav 没有对应 .txt，只参与混音，用来验收真实贝司/吉他/人声下的误报率。
    """
    tracks = [_read_wav(folder / f"{cls}.wav") for cls in CLASSES if (folder / f"{cls}.wav").exists()]
    if not tracks:
        raise SystemExit(f"{folder} 里没有找到 <鼓件>.wav")
    extra = folder / "backing.wav"
    if backing and extra.exists():
        tracks.append(_read_wav(extra))            # 干扰轨：与鼓同响度进入 DSP
    size = max(track.size for track in tracks)
    pcm = np.zeros(size, dtype=np.float32)
    for track in tracks:
        pcm[:track.size] += track
    peak = float(np.max(np.abs(pcm))) if pcm.size else 0.0
    if peak > 0.98:                                 # 统一缩放到安全余量，不硬裁剪
        pcm = pcm * (0.95 / peak)
    truth: dict[tuple[str, float], float] = {}
    midi = folder / "drums.mid"
    if midi.exists():
        import drum_midi
        truth = drum_midi.to_truth(drum_midi.parse(midi))
    else:
        for cls in CLASSES:
            txt = folder / f"{cls}.txt"
            if not txt.exists():
                continue
            for line in txt.read_text().splitlines():
                parts = line.split()
                if parts:
                    truth[(cls, round(float(parts[0]), 3))] = float(parts[1]) if len(parts) > 1 else 1.0
    return pcm, truth, 120.0



def _match(hits, truth, cls: str):
    """单类 1-to-1 最优匹配：按时间差全局升序配对，返回未匹配检出数供 FP 统计。"""
    detected = [(t, v) for name, t, v in hits if name == cls]
    expected = [t for (name, t) in truth if name == cls]
    used: set[int] = set()
    tp, latency, pairs = 0, [], []
    candidates = sorted(
        (abs(found - target), i, j)
        for i, target in enumerate(expected)
        for j, (found, _v) in enumerate(detected) if abs(found - target) <= TOL)
    matched_truth: set[int] = set()
    for _dist, i, j in candidates:
        if i in matched_truth or j in used:
            continue
        matched_truth.add(i)
        used.add(j)
        tp += 1
        latency.append(abs(detected[j][0] - expected[i]))
        pairs.append((truth[(cls, expected[i])], detected[j][1]))
    fp = len(detected) - len(used)     # 该类真实未命中真值的误报
    fn = len(expected) - tp
    precision = tp / max(1, tp + fp)
    recall = tp / max(1, tp + fn)
    f1 = 0.0 if precision + recall == 0 else 2 * precision * recall / (precision + recall)
    return f1, precision, recall, latency, pairs, fp


def score(hits, truth, supported=None) -> dict:
    """任意后端都能复用：hits=[(class, 秒, velocity)] → 同一套 ±30ms 指标。"""
    report: dict[str, dict] = {}
    pairs: list[tuple[float, float]] = []
    per_class_pairs: dict[str, list[tuple[float, float]]] = {c: [] for c in CLASSES}
    unmatched = 0
    for cls in CLASSES:
        f1, precision, recall, latency, cls_pairs, cls_fp = _match(hits, truth, cls)
        unmatched += cls_fp
        pairs.extend(cls_pairs)
        per_class_pairs[cls].extend(cls_pairs)
        report[cls] = {"f1": round(f1, 3), "precision": round(precision, 3),
                       "recall": round(recall, 3),
                       "supported": cls in (supported or CLASSES),
                       "latency_ms": round(1000 * float(np.median(latency)) if latency else 0.0, 1)}
    expected = len(truth)
    # 真实误报率：4 类未匹配任何真值的检出总数 / 真值总数（不再截断相减）
    false_rate = unmatched / max(1, expected)
    r = 0.0
    if len(pairs) >= 3:
        xs, ys = zip(*pairs)
        r = float(np.corrcoef(xs, ys)[0, 1]) if np.std(xs) > 0 and np.std(ys) > 0 else 0.0
    latencies = [v["latency_ms"] for v in report.values() if v["latency_ms"]]
    def _r(values: list[tuple[float, float]]) -> float:
        if len(values) < 3:
            return 0.0
        xs, ys = zip(*values)
        if len(set(xs)) < 2 or len(set(ys)) < 2:
            return 0.0
        return float(np.corrcoef(xs, ys)[0, 1])

    return {"classes": report, "false_rate": round(max(0.0, false_rate), 3),
            "velocity_r": round(r, 3),
            "velocity_r_by_class": {c: round(_r(per_class_pairs[c]), 3) for c in CLASSES},
            "latency_ms": round(float(np.median(latencies)) if latencies else 0.0, 1),
            "hits": len(hits), "truth": expected}


def evaluate(pcm, truth, bpm: float = 120.0, genre: str = "pop",
             engine: str = "v2") -> dict:
    hits, supported = run_engine(engine, pcm, rate=RATE, bpm=bpm, genre=genre)
    return score(hits, truth, supported)


def stewart_violations() -> int:
    """满幅打击经软膝 + Stewart 联合包络后是否仍越界（应为 0）。"""
    bad = 0
    for hit_gain, _hh, sway, hit in BUDGET.values():
        pitch = soft_knee(14.0 * hit * hit_gain, 18.0)
        roll = soft_knee(14.0 * hit * hit_gain + 8.0 * sway, 18.0)
        p_rad, r_rad = stewart_clamp(math.radians(pitch), math.radians(roll))
        if (abs(math.degrees(p_rad)) > 18.0 or abs(math.degrees(r_rad)) > 18.0
                or abs(math.degrees(p_rad)) + abs(math.degrees(r_rad)) > 26.0 + 1e-6):
            bad += 1
    return bad


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--stems", type=Path, help="分轨目录（<鼓件>.wav + drums.mid）")
    parser.add_argument("--no-gate", action="store_true", help="不按验收线返回非零")
    parser.add_argument("--genre", default="pop", help="混音母类，默认 pop")
    parser.add_argument("--no-backing", action="store_true", help="忽略 backing.wav")
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--engine", default="v2",
                        choices=("v2", "rt", "adtof", "both"),
                        help="判定后端：v2=DrumEngine，rt=48k 因果检测器，adtof=ADTOF 预训练，both=v2+rt")
    args = parser.parse_args()
    if args.stems:
        pcm, truth, bpm = _load_stem_dir(args.stems, backing=not args.no_backing)
    else:
        pcm, truth, bpm = synth()
    engines = ("v2", "rt") if args.engine == "both" else (args.engine,)
    reports = {name: evaluate(pcm, truth, bpm, genre=args.genre, engine=name)
               for name in engines}
    report = reports[engines[-1]]          # 验收以最后一个引擎为准
    report["stewart_violations"] = stewart_violations()
    report["engines"] = reports
    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        for name, rep in reports.items():
            print(f"\n[{name}] hits={rep['hits']} truth={rep['truth']} 误报率={rep['false_rate']:.3f}"
                  f" 延迟={rep['latency_ms']:.1f}ms\n  {'drum':6s} {'F1':>6s} {'P':>6s} {'R':>6s} {'lat':>5s}")
            for cls, row in rep["classes"].items():
                mark = "" if row["supported"] else "  （该引擎不支持）"
                print(f"  {cls:6s} {row['f1']:6.3f} {row['precision']:6.3f}"
                      f" {row['recall']:6.3f} {row['latency_ms']:8.1f}{mark}")
        by = report["velocity_r_by_class"]
        print(f"误报率 {report['false_rate']:.3f} (<{MAX_FALSE}) | velocity r={report['velocity_r']:.2f}"
              f"（kick {by['kick']:.2f} / snare {by['snare']:.2f} / tom {by['tom']:.2f}"
              f" / hat {by['hat']:.2f}）| 延迟 {report['latency_ms']:.1f}ms"
              f" | Stewart 违例 {report['stewart_violations']}")
    failed = (any(report["classes"][c]["f1"] < TARGET[c] for c in CLASSES)
              or report["false_rate"] > MAX_FALSE or report["stewart_violations"] > 0)
    return 0 if (args.no_gate or not failed) else 1


if __name__ == "__main__":
    raise SystemExit(main())
