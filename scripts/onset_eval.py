"""scripts/onset_eval.py — 实时 Kick/Snare 检测器的 P/R/F1 评测（±30 ms 匹配口径）。

两种语料，同一套指标：
  --synth           内置 48 kHz 合成鼓组（多速度/力度/编配 + 可选贝斯与人声干扰）
  --stems DIR       真实分轨目录：kick.wav / snare.wav / hat.wav / backing.wav；
                    同名 <cls>.txt 每行一个秒数当标注（与 scripts/eval_drums.py 同约定）

  python scripts/onset_eval.py --synth
  python scripts/onset_eval.py --stems data/PatientZero --json baseline.json

指标：±tol 内一对一匹配；P = 命中/检出，R = 命中/真值，F1 = 2PR/(P+R)，
另出 matched 的平均时间偏差（正=检出偏晚）与每类误报数。
"""
from __future__ import annotations

import argparse
import json
import sys
import wave
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import numpy as np

from motion.rt_dsp import KickSnareDetector, OnsetConfig

RATE = 48000
BLOCK, TOL_MS = 512, 30.0
CLASSES = ("kick", "snare", "hat")


# --- 合成语料 ---------------------------------------------------------
def _bandpass(x: np.ndarray, lo: float, hi: float, rate: int = RATE) -> np.ndarray:
    spec = np.fft.rfft(x)
    freq = np.fft.rfftfreq(x.size, 1.0 / rate)
    spec[(freq < lo) | (freq > hi)] = 0.0
    return np.fft.irfft(spec, x.size)


def _hit(cls: str, seed: int, *, soft: bool = False) -> np.ndarray:
    rng = np.random.default_rng(seed)
    n = int(RATE * 0.3)
    t = np.arange(n) / RATE
    if cls == "kick":
        freq = 62.0 * (1.0 - 0.45 * t / 0.12)
        body = np.sin(2 * np.pi * np.cumsum(np.clip(freq, 30.0, 90.0)) / RATE)
        body *= np.exp(-t / 0.045)
        if soft:      # 软攻击底鼓：没有 1.8–5kHz 锤头（现代流行常见的 sub-kick）
            return (0.85 * body).astype(np.float32)
        click = _bandpass(rng.standard_normal(n), 1800.0, 5000.0)
        click /= max(1e-9, float(np.abs(click).max()))
        return (0.75 * body + 0.28 * click * np.exp(-t / 0.004)).astype(np.float32)
    if cls == "snare":
        body = np.sin(2 * np.pi * 210 * t) * np.exp(-t / 0.035)
        wire = _bandpass(rng.standard_normal(n), 1800.0, 6500.0)
        wire /= max(1e-9, float(np.abs(wire).max()))
        return (0.40 * body + 0.36 * wire * np.exp(-t / 0.060)).astype(np.float32)
    hats = _bandpass(rng.standard_normal(n), 5000.0, 9000.0)
    hats /= max(1e-9, float(np.abs(hats).max()))
    return (0.30 * hats * np.exp(-t / 0.022)).astype(np.float32)


def _backing(seconds: float, seed: int, *, bass: bool, vocal: bool) -> np.ndarray:
    n = int(RATE * seconds)
    t = np.arange(n) / RATE
    out = np.zeros(n, dtype=np.float32)
    if bass:      # 808 风格：每拍一记衰减正弦 + 轻微滑音
        rng = np.random.default_rng(seed)
        for start in range(0, n, int(RATE * 0.5)):
            size = min(int(RATE * 0.45), n - start)
            tb = np.arange(size) / RATE
            f = 52.0 * (1.0 - 0.12 * tb / 0.45) + rng.uniform(-1.5, 1.5)
            env = np.exp(-tb / 0.20)
            out[start:start + size] += (0.30 * np.sin(2 * np.pi * np.cumsum(f) / RATE) * env)
    if vocal:     # 持续谐波，模拟人声/铺底
        for k, f in enumerate((220.0, 330.0, 440.0, 660.0)):
            out += (0.10 / (k + 2) * np.sin(2 * np.pi * f * t)
                    * (1.0 + 0.3 * np.sin(2 * np.pi * 4.0 * t))).astype(np.float32)
    return out.astype(np.float32)


def synth_song(bpm: float, seconds: float = 12.0, seed: int = 7, *,
               bass: bool = False, vocal: bool = False, fill: bool = True,
               soft_kick: bool = False, snare_roll: bool = False):
    """四件套：kick 1&3、snare 2&4、hat 八分；fill=True 时末尾加 16 分 kick 滚奏。"""
    beat = 60.0 / bpm
    n = int(RATE * seconds)
    pcm = _backing(seconds, seed, bass=bass, vocal=vocal)
    truth: dict[str, list[float]] = {name: [] for name in CLASSES}
    hits = {cls: _hit(cls, seed + i, soft=soft_kick and cls == "kick")
            for i, cls in enumerate(CLASSES)}
    grades = (0.35, 0.55, 0.75, 1.0)
    count = {name: 0 for name in CLASSES}

    def place(cls: str, at: float, gain: float = 1.0) -> None:
        start = int(at * RATE)
        hit = hits[cls]
        if start < 0 or start + hit.size > n:
            return
        velocity = grades[count[cls] % len(grades)]
        count[cls] += 1
        pcm[start:start + hit.size] += hit * float(velocity * gain)
        truth[cls].append(at * 1000.0)

    beat_i = 0
    tail = seconds - 1.9            # 最后 1.9s 留给 fill，避免与主循环重叠
    while beat_i * beat / 2 < tail:
        at = beat_i * beat / 2
        if beat_i % 4 == 0:
            place("kick", at)
        elif beat_i % 4 == 2:
            place("snare", at)
        else:
            place("hat", at)
        beat_i += 1
    if snare_roll:  # 01:20 那种 100ms 间隔的军鼓滚奏（加花）
        for k in range(12):
            place("snare", tail - 1.2 + k * 0.1, gain=0.7)
    if fill:      # 末尾 16 分 kick 滚奏（上一轮漏检的场景）
        for k in range(8):
            place("kick", tail + 0.2 + k * beat / 4, gain=0.8)
    peak = float(np.max(np.abs(pcm))) if pcm.size else 0.0
    if peak > 0.98:
        pcm *= 0.95 / peak
    return pcm.astype(np.float32), truth


# --- 真实分轨 ---------------------------------------------------------
def _read_wav(path: Path) -> np.ndarray:
    with wave.open(str(path), "rb") as handle:
        rate, ch, width = handle.getframerate(), handle.getnchannels(), handle.getsampwidth()
        raw = handle.readframes(handle.getnframes())
    data = (np.frombuffer(raw, dtype="<i2").astype(np.float32) / 32768.0 if width == 2
            else np.frombuffer(raw, dtype="<i4").astype(np.float32) / 2147483648.0)
    if ch > 1:
        data = data.reshape(-1, ch).mean(axis=1)
    if rate != RATE:
        count = max(1, round(data.size * RATE / rate))
        data = np.interp(np.arange(count) * (rate / RATE), np.arange(data.size), data)
    return data.astype(np.float32)


def load_stems(folder: Path, backing: bool = True):
    tracks = [_read_wav(folder / f"{cls}.wav") for cls in CLASSES if (folder / f"{cls}.wav").exists()]
    if not tracks:
        raise SystemExit(f"{folder} 里没有 kick.wav / snare.wav / hat.wav")
    extra = folder / "backing.wav"
    if backing and extra.exists():
        tracks.append(_read_wav(extra))
    size = max(track.size for track in tracks)
    pcm = np.zeros(size, dtype=np.float32)
    for track in tracks:
        pcm[:track.size] += track
    truth: dict[str, list[float]] = {}
    for cls in CLASSES:
        label = folder / f"{cls}.txt"
        truth[cls] = ([float(line) * 1000.0 for line in label.read_text().split() if line.strip()]
                      if label.exists() else [])
    return pcm, truth


# --- 评测 -------------------------------------------------------------
def evaluate(pcm: np.ndarray, truth: dict[str, list[float]], cfg: OnsetConfig | None = None,
             tol: float = TOL_MS):
    det = KickSnareDetector(cfg)
    found: dict[str, list[float]] = {name: [] for name in CLASSES}
    for start in range(0, pcm.size, BLOCK):
        for event in det.feed(pcm[start:start + BLOCK]):
            if event.kind in found:
                found[event.kind].append(event.timestamp_ms)
    report: dict[str, dict] = {}
    for cls in CLASSES:
        want = sorted(truth.get(cls, []))
        got = sorted(found[cls])
        used = [False] * len(want)
        offsets, unmatched = [], 0
        for at in got:
            best, dist = -1, tol
            for i, ref in enumerate(want):
                if used[i]:
                    continue
                gap = abs(ref - at)
                if gap <= dist:
                    best, dist = i, gap
            if best >= 0:
                used[best] = True
                offsets.append(at - want[best])
            else:
                unmatched += 1
        hit = sum(used)
        prec = hit / len(got) if got else 0.0
        rec = hit / len(want) if want else 0.0
        f1 = 2 * prec * rec / (prec + rec) if (prec + rec) else 0.0
        report[cls] = {"truth": len(want), "detected": len(got), "hit": hit,
                       "precision": round(prec, 3), "recall": round(rec, 3),
                       "f1": round(f1, 3), "false": unmatched,
                       "bias_ms": round(float(np.mean(offsets)), 1) if offsets else 0.0}
    mean_f1 = float(np.mean([report[c]["f1"] for c in ("kick", "snare")]))
    return report, mean_f1


def _print(report: dict, title: str) -> None:
    print(f"\n{title}")
    print("  class   truth  det  hit  false   P      R      F1    bias")
    for cls in CLASSES:
        r = report[cls]
        print(f"  {cls:6s} {r['truth']:5d} {r['detected']:4d} {r['hit']:4d} {r['false']:5d}"
              f"  {r['precision']:.2f}   {r['recall']:.2f}   {r['f1']:.2f}  {r['bias_ms']:+.0f}ms")


def main() -> None:
    parser = argparse.ArgumentParser(description="Kick/Snare 检测器 F1 评测")
    parser.add_argument("--synth", action="store_true", help="跑内置合成语料")
    parser.add_argument("--stems", type=Path, default=None, help="真实分轨目录")
    parser.add_argument("--tol", type=float, default=TOL_MS, help="匹配窗（ms）")
    parser.add_argument("--json", type=Path, default=None, help="把结果写成 JSON 基线")
    parser.add_argument("--no-backing", action="store_true", help="分轨评测时不混干扰轨")
    args = parser.parse_args()
    tol = args.tol
    results = {}
    if args.synth or args.stems is None:
        cases = {
            "synth 90bpm": synth_song(90.0, seed=3),
            "synth 120bpm": synth_song(120.0, seed=7),
            "synth 140bpm+808+vocal": synth_song(140.0, seed=11, bass=True, vocal=True),
            "synth 94bpm soft-kick+808": synth_song(94.0, seed=5, bass=True, vocal=True,
                                                    soft_kick=True),
            "synth 120bpm snare-roll": synth_song(120.0, seed=13, snare_roll=True),
        }
        f1s = []
        for name, (pcm, truth) in cases.items():
            report, mean_f1 = evaluate(pcm, truth, tol=tol)
            _print(report, name)
            results[name] = {"report": report, "mean_f1": round(mean_f1, 3)}
            f1s.append(mean_f1)
        print(f"\n合成语料 kick+snare 平均 F1 = {float(np.mean(f1s)):.3f}")
        results["synth_mean_f1"] = round(float(np.mean(f1s)), 3)
    if args.stems is not None:
        pcm, truth = load_stems(args.stems, backing=not args.no_backing)
        report, mean_f1 = evaluate(pcm, truth, tol=tol)
        _print(report, f"{args.stems.name}（真实分轨，tol={tol:.0f}ms）")
        results[args.stems.name] = {"report": report, "mean_f1": round(mean_f1, 3)}
    if args.json is not None:
        args.json.write_text(json.dumps(results, indent=2, ensure_ascii=False))
        print(f"\n已写 JSON：{args.json}")


if __name__ == "__main__":
    main()
