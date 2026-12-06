"""scripts/drum_synth.py — 合成鼓组真值：kick 每拍、snare 2/4、hat 八分、tom 加花。

闭合踩镲用 ≥3.5 kHz 带通噪声（真实踩镲没有 130–2200 Hz 通量），军鼓用 1.8–6.5 kHz
带通噪声 + 200 Hz 鼓腔，力度按六档 0.30–1.00 分层循环，保证每类都有完整梯度。
"""
from __future__ import annotations

import numpy as np

RATE, FRAME = 16000, 160  # 10ms hop，与 motion/spectral.py 对齐
CLASSES = ("kick", "snare", "tom", "hat")


def _bandpass(noise: np.ndarray, lo: float, hi: float) -> np.ndarray:
    """频域带通：闭合踩镲必须是高通噪声，不能拿宽频白噪声冒充。"""
    spectrum = np.fft.rfft(noise)
    freq = np.fft.rfftfreq(noise.size, 1 / RATE)
    spectrum[(freq < lo) | (freq > hi)] = 0.0
    return np.fft.irfft(spectrum, noise.size)


def _hit(cls: str, rng, n=FRAME * 4) -> np.ndarray:
    t = np.arange(n) / RATE
    if cls == "kick":
        # 真实底鼓：60–90 Hz 主体 + 1.8–5 kHz 带限击槌声（不含 5 kHz 以上镲片能量）
        click = _bandpass(rng.standard_normal(n), 1800.0, 5000.0)
        click /= max(1e-12, float(np.max(np.abs(click))))
        return (0.70 * np.sin(2 * np.pi * 70 * t) * np.exp(-t * 18)
                + 0.22 * click * np.exp(-t * 90)).astype(np.float32)
    if cls == "snare":
        snap = _bandpass(rng.standard_normal(n), 1800.0, 6500.0)
        snap /= max(1e-12, float(np.max(np.abs(snap))))
        return (0.34 * snap * np.exp(-t * 26)
                + 0.38 * np.sin(2 * np.pi * 200 * t) * np.exp(-t * 30)).astype(np.float32)
    if cls == "tom":
        return (0.6 * np.sin(2 * np.pi * 150 * t) * np.exp(-t * 12)
                + 0.1 * rng.standard_normal(n) * np.exp(-t * 60)).astype(np.float32)
    hats = _bandpass(rng.standard_normal(n), 3500.0, 7900.0)  # 闭合踩镲 ≥3.5 kHz
    hats /= max(1e-12, float(np.max(np.abs(hats))))
    return (0.30 * hats * np.exp(-t * 45)).astype(np.float32)


def synth(seed: int = 7, seconds: float = 20.0):
    """四件套：kick 每拍、snare 2/4 拍、hat 八分、tom 加花；力度 0.30–1.00 随机。"""
    rng = np.random.default_rng(seed)
    total = int(RATE * seconds)
    pcm = (0.004 * rng.standard_normal(total)).astype(np.float32)
    truth: dict[tuple[str, float], float] = {}
    bpm = float(rng.uniform(90, 140))
    beat = 60.0 / bpm

    ladder = {"kick": 0, "snare": 0, "tom": 0, "hat": 0}
    grades = (0.30, 0.42, 0.55, 0.68, 0.80, 1.00)

    def place(cls: str, at: float) -> None:
        if at >= seconds - 0.2:
            return
        # 力度分层循环：保证每类都覆盖 0.30–1.00 的完整梯度（否则 r 无方差）
        velocity = grades[ladder[cls] % len(grades)]
        ladder[cls] += 1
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


