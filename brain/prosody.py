"""Small, local-only voice envelope for the stage. No PCM leaves this process."""

import numpy as np


class VoiceMeter:
    def __init__(self) -> None:
        self.level = 0.0

    def features(self, audio: np.ndarray, level: float) -> dict[str, float]:
        accent = min(1.0, max(0.0, level - self.level) * 12)
        self.level = level
        return {"pitch": pitch(audio) if level > 0.012 else 0.0, "accent": accent}


def pitch(audio: np.ndarray) -> float:
    """Bounded log pitch from a 4 kHz autocorrelation; zero for unvoiced frames."""
    size = min(960, audio.size) // 4 * 4
    if size < 480:
        return 0.0
    y = audio[:size].reshape(-1, 4).mean(axis=1)
    y -= y.mean()
    corr = np.correlate(y, y, mode="full")[len(y) - 1:]
    if corr[0] < 1e-6:
        return 0.0
    peaks = [i for i in range(9, 51) if corr[i - 1] <= corr[i] > corr[i + 1]]
    strength = max((corr[i] for i in peaks), default=0.0)
    if strength / corr[0] < 0.43:
        return 0.0
    lag = next(i for i in peaks if corr[i] >= 0.9 * strength)
    return float(np.clip(np.log2(4000 / (lag * 155)), -1, 1))
