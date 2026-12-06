"""scripts/eval_drums.py — 离线鼓件评测（v2.0 §7 验收口径）。

默认用 numpy 合成 8 大母类的鼓组 stem（真值已知、零依赖、可进 CI）：
  python scripts/eval_drums.py                 # 合成集
  python scripts/eval_drums.py --stems DIR     # 真实分轨：DIR/<母类>/<鼓件>.wav 或任意 wav + 同名 .txt 标注
指标：F1@±30ms、误报率、velocity Pearson r、平均延迟、Stewart 违例次数。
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

from motion.drums import DrumEngine
from motion.safety import soft_knee, stewart_clamp
from music.budget import BUDGET

RATE, FRAME = 16000, 160  # 10ms hop，与 motion/spectral.py 对齐
TOL = 0.030
CLASSES = ("kick", "snare", "tom", "hat")
TARGET = {"kick": 0.85, "snare": 0.78, "tom": 0.65, "hat": 0.72}
MAX_FALSE = 0.08


def _hit(cls: str, rng, n=FRAME * 4) -> np.ndarray:
    t = np.arange(n) / RATE
    if cls == "kick":
        return (0.7 * np.sin(2 * np.pi * 70 * t) * np.exp(-t * 18)
                + 0.15 * rng.standard_normal(n) * np.exp(-t * 90)).astype(np.float32)
    if cls == "snare":
        return (0.32 * rng.standard_normal(n) * np.exp(-t * 26)
                + 0.35 * np.sin(2 * np.pi * 200 * t) * np.exp(-t * 30)).astype(np.float32)
    if cls == "tom":
        return (0.6 * np.sin(2 * np.pi * 150 * t) * np.exp(-t * 12)
                + 0.1 * rng.standard_normal(n) * np.exp(-t * 60)).astype(np.float32)
    return (0.22 * rng.standard_normal(n) * np.exp(-t * 45)).astype(np.float32)


def synth(seed: int = 7, seconds: float = 20.0):
    """四件套：kick 每拍、snare 2/4 拍、hat 八分、tom 加花；力度 0.30–1.00 随机。"""
    rng = np.random.default_rng(seed)
    total = int(RATE * seconds)
    pcm = (0.004 * rng.standard_normal(total)).astype(np.float32)
    truth: dict[tuple[str, float], float] = {}
    bpm = float(rng.uniform(90, 140))
    beat = 60.0 / bpm

    def place(cls: str, at: float) -> None:
        if at >= seconds - 0.2:
            return
        velocity = float(rng.uniform(0.30, 1.0))
        wave = _hit(cls, rng) * velocity
        start = int(at * RATE)
        pcm[start:start + wave.size] += wave
        truth[(cls, round(at, 3))] = velocity

    bar = 0
    t = 0.5
    while t < seconds - 1:
        place("kick", t)
        place("hat", t)
        place("hat", t + beat / 2)
        if bar % 4 == 3:          # 第 4 拍换成 tom 加花
            place("tom", t + beat / 2 * 3)
        else:
            place("snare", t + beat)
            place("hat", t + beat)
        bar += 1
        t += beat * 2
    return pcm, truth, bpm


def _load_stem_dir(folder: Path):
    """真实分轨：<鼓件>.wav + <鼓件>.txt（每行一个起音秒数，或 "t velocity"）。"""
    pcm, truth, bpm = None, {}, 120.0
    for cls in CLASSES:
        wav, txt = folder / f"{cls}.wav", folder / f"{cls}.txt"
        if not wav.exists():
            continue
        with wave.open(str(wav), "rb") as handle:
            data = np.frombuffer(handle.readframes(handle.getnframes()), dtype="<i2")
            pcm = data.astype(np.float32) / 32768.0 if pcm is None else pcm
        if txt.exists():
            for line in txt.read_text().splitlines():
                parts = line.split()
                if parts:
                    truth[(cls, round(float(parts[0]), 3))] = float(parts[1]) if len(parts) > 1 else 1.0
    if pcm is None:
        raise SystemExit(f"{folder} 里没有找到 <鼓件>.wav")
    return pcm, truth, bpm


def detect(pcm, bpm: float = 120.0):
    engine = DrumEngine(RATE)
    engine.bpm = bpm
    fps = RATE / FRAME
    hits: list[tuple[str, float, float]] = []
    for i in range(pcm.size // FRAME):
        now = i / fps
        feats = engine.feed(pcm[i * FRAME:(i + 1) * FRAME], now)
        for event in feats.events:
            hits.append((event.drum_class, event.t, event.velocity))
    return hits


def _match(hits, truth, cls: str):
    detected = [(t, v) for name, t, v in hits if name == cls]
    expected = [(name, t) for (name, t) in truth if name == cls]
    used = set()
    tp, latency, pairs = 0, [], []
    for _name, target in expected:
        best, at = None, None
        for j, (found, _v) in enumerate(detected):
            if j in used or abs(found - target) > TOL:
                continue
            if best is None or abs(found - target) < best:
                best, at = abs(found - target), j
        if at is not None:
            used.add(at)
            tp += 1
            latency.append(abs(detected[at][0] - target))
            pairs.append((truth[(cls, target)], detected[at][1]))
    fp = len(detected) - len(used)
    fn = len(expected) - tp
    precision = tp / max(1, tp + fp)
    recall = tp / max(1, tp + fn)
    f1 = 0.0 if precision + recall == 0 else 2 * precision * recall / (precision + recall)
    return f1, precision, recall, latency, pairs


def evaluate(pcm, truth, bpm: float = 120.0) -> dict:
    hits = detect(pcm, bpm)
    report: dict[str, dict] = {}
    pairs: list[tuple[float, float]] = []
    for cls in CLASSES:
        f1, precision, recall, latency, cls_pairs = _match(hits, truth, cls)
        pairs.extend(cls_pairs)
        report[cls] = {"f1": round(f1, 3), "precision": round(precision, 3),
                       "recall": round(recall, 3),
                       "latency_ms": round(1000 * float(np.median(latency)) if latency else 0.0, 1)}
    expected = len(truth)
    false_rate = (len(hits) - sum(1 for name, _t in truth if name in CLASSES)) / max(1, expected) \
        if expected else 0.0
    r = 0.0
    if len(pairs) >= 3:
        xs, ys = zip(*pairs)
        r = float(np.corrcoef(xs, ys)[0, 1]) if np.std(xs) > 0 and np.std(ys) > 0 else 0.0
    latencies = [v["latency_ms"] for v in report.values() if v["latency_ms"]]
    return {"classes": report, "false_rate": round(max(0.0, false_rate), 3),
            "velocity_r": round(r, 3),
            "latency_ms": round(float(np.median(latencies)) if latencies else 0.0, 1),
            "hits": len(hits), "truth": expected}


def stewart_violations() -> int:
    """满幅打击经过软膝 + Stewart 联合包络后是否仍越界（应为 0）。"""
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
    parser.add_argument("--stems", type=Path, help="真实分轨目录（<鼓件>.wav + .txt）")
    parser.add_argument("--no-gate", action="store_true", help="不按验收线返回非零")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()
    pcm, truth, bpm = _load_stem_dir(args.stems) if args.stems else synth()
    report = evaluate(pcm, truth, bpm)
    report["stewart_violations"] = stewart_violations()
    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        print(f"{'drum':6s} {'F1':>6s} {'P':>6s} {'R':>6s} {'lat(ms)':>8s}  目标")
        for cls, row in report["classes"].items():
            print(f"{cls:6s} {row['f1']:6.3f} {row['precision']:6.3f} {row['recall']:6.3f}"
                  f" {row['latency_ms']:8.1f}  {TARGET[cls]:.2f}")
        print(f"误报率 {report['false_rate']:.3f} (<{MAX_FALSE}) | velocity r={report['velocity_r']:.2f}"
              f" | 延迟 {report['latency_ms']:.1f}ms | Stewart 违例 {report['stewart_violations']}")
    failed = (any(report["classes"][c]["f1"] < TARGET[c] for c in CLASSES)
              or report["false_rate"] > MAX_FALSE or report["stewart_violations"] > 0)
    return 0 if (args.no_gate or not failed) else 1


if __name__ == "__main__":
    raise SystemExit(main())
