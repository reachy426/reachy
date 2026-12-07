"""scripts/onset_review.py — 判定台账复盘：把每条 FN 归因到「带外 / 门控 / 不应期」。

读一个 drum-decisions CSV（DRUM_DEBUG_UI=1 时自动生成），输出：
  1. 检出 / FN / FP / 近失 的计数与 snare 重复触发率；
  2. 每条 FN 最近的一条 reject 行（±300ms 内）以及最弱的门控因子；
  3. 按「归因类型」汇总，直接指向下一步该调哪个参数。

  python scripts/onset_review.py ~/Downloads/xxx-Taylor-Swift.csv
"""
from __future__ import annotations

import argparse
import csv
import statistics as st
from collections import Counter
from itertools import pairwise
from pathlib import Path

VALUES = ("d_kick", "d_wire", "r_low", "g_kick", "g_click", "body_share", "flat_hi",
          "level_gate", "g_snare")
GATES = ("g_kick", "g_click", "g_snare")   # 真正会乘到激活上的门（r_low 是原始比值）
# 门控因子 → 调参建议
HINTS = {
    "g_kick": "R_low 低频主导门：808/贝斯抢了 40–110Hz（需要 click 协同或重定义 R_low）",
    "g_click": "鼓槌点击协同门：1.5–4kHz 没有同步瞬态（纯正弦低音 / 软鼓槌）",
    "g_snare": "响弦门（body/flat/低频主导度之一塌了）：带外或被低频压住",
    "g_snap": "同 g_snare（旧列名）",
    "body_share": "鼓腔/响弦能量比：150–300Hz 腔体不在预期位置（P1 频段自校准）",
    "flat_hi": "频谱平坦度：响弦区太窄带（人声/吉他）或太平（镲片）",
    "level_gate": "近零帧伪通量门：这一帧能量远低于近期峰值",
}


def _num(value: str | None) -> float | None:
    try:
        return float(value) if value not in (None, "") else None
    except ValueError:
        return None


def _nearest(rows: list[dict], kind: str, at: float, span: float = 300.0) -> dict | None:
    best, dist = None, span
    for row in rows:
        if row["kind"] != kind:
            continue
        gap = abs(float(row["position_ms"]) - at)
        if gap <= dist:
            best, dist = row, gap
    return best


def _attribute(fn: dict, rejects: list[dict]) -> tuple[str, str, float]:
    """FN → (归因, 最弱因子名, 因子值)。"""
    hit = _nearest(rejects, fn["kind"], float(fn["position_ms"]))
    if hit is None:
        return "无近失记录（激活量从未接近阈值 → 带外/HPSS 被吃）", "-", 0.0
    factors = {k: _num(hit.get(k)) for k in GATES}
    factors = {k: v for k, v in factors.items() if v is not None}
    if hit["source"] != "reject":
        return "判定已触发但时间偏移 >50ms（对齐/延迟问题）", "-", 0.0
    reason = hit.get("reason", "")
    raw, thr = _num(hit.get("raw_score")) or 0.0, _num(hit.get("threshold")) or 0.0
    if reason == "shadow":
        return "阴影窗内候选太弱（衰减尾巴，已按设计挡住）", "-", 0.0
    if reason == "unarmed":
        return "迟滞未回位（rearm_ratio 偏紧）", "-", 0.0
    if reason == "refractory":
        return "不应期吞掉（T_min 偏长或重复触发）", "-", 0.0
    weak = min(factors.items(), key=lambda kv: kv[1]) if factors else ("-", 1.0)
    return f"过门限前被压低：{weak[0]}={weak[1]:.2f}（raw {raw:.2f} / thr {thr:.2f}）", weak[0], weak[1]


JITTER_MS = 120.0     # 标注抖动：FN 距同件检出小于此值视为「其实检到了」


def _matched(t_ms: float, autos: list[float], span: float = JITTER_MS) -> bool:
    return any(abs(t_ms - a) <= span for a in autos)


def report(path: Path) -> None:
    with path.open(encoding="utf-8") as handle:
        rows = list(csv.DictReader(handle))
    if not rows:
        print("空表")
        return
    auto = [r for r in rows if r["source"] == "auto"]
    fn = [r for r in rows if r["source"] == "FN"]
    fp = [r for r in rows if r["source"] == "FP"]
    rejects = [r for r in rows if r["source"] == "reject"]
    span = (float(rows[-1]["position_ms"]) - float(rows[0]["position_ms"])) / 1000.0
    print(f"{path.name}  跨度 {span:.0f}s")
    print(f"  检出 {len(auto)} | FN {len(fn)} | FP {len(fp)} | 近失 {len(rejects)}"
          f" | 近失原因 {dict(Counter(r['reason'] for r in rejects))}")
    for kind in ("kick", "snare"):
        autos = sorted(float(r["position_ms"]) for r in auto if r["kind"] == kind)
        marks = [float(r["position_ms"]) for r in fn if r["kind"] == kind]
        jitter = sum(1 for t in marks if _matched(t, autos))
        net = len(marks) - jitter
        recall = len(autos) / (len(autos) + net) if (len(autos) + net) else 0.0
        print(f"  {kind:5s}: 召回≈{recall:.0%}（检出 {len(autos)}，净漏 {net}，"
              f"另 {jitter} 条 FN 落在检出 ±{JITTER_MS:.0f}ms 内=标注抖动）")
    for kind in ("kick", "snare"):
        ts = sorted(float(r["position_ms"]) for r in auto if r["kind"] == kind)
        dup = sum(1 for a, b in pairwise(ts) if 80 <= b - a <= 220)
        margins = [(float(r["raw_score"]), float(r["threshold"]))
                   for r in auto if r["kind"] == kind
                   and _num(r.get("raw_score")) and _num(r.get("threshold"))]
        ratio = st.median([a / b for a, b in margins]) if margins else float("nan")
        print(f"  {kind:5s}: 检出 {len(ts):3d} 重复对 {dup:2d} 余量中位 {ratio:.2f}")
    for kind in ("kick", "snare"):
        autos = sorted(float(r["position_ms"]) for r in auto if r["kind"] == kind)
        subset = [r for r in fn if r["kind"] == kind
                  and not _matched(float(r["position_ms"]), autos)]
        if not subset:
            continue
        print(f"\n  {kind} 的 {len(subset)} 条净 FN 归因：")
        tally: Counter[str] = Counter()
        for row in subset:
            why, _weak, _value = _attribute(row, rejects)
            tally[why.split("（")[0]] += 1
            print(f"    {float(row['position_ms']) / 1000:7.2f}s  {why}")
        print("  汇总：")
        for why, count in tally.most_common():
            hint = next((h for k, h in HINTS.items() if k in why), "")
            print(f"    {count:3d}× {why}" + (f" → {hint}" if hint else ""))


def main() -> None:
    parser = argparse.ArgumentParser(description="判定台账复盘（FN 归因）")
    parser.add_argument("csv", type=Path)
    args = parser.parse_args()
    report(args.csv)


if __name__ == "__main__":
    main()
