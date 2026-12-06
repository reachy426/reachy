"""music/classifier.py — 纯函数曲风判定：艺人标签优先，DSP 兜底。"""

from __future__ import annotations

from music.presets import DEFAULT_PRESET

MARGIN = 0.2

GENRE_KEYWORDS: dict[str, tuple[str, ...]] = {
    "funk": ("funk", "disco", "groove", "boogie", "nu-funk"),
    "edm": ("edm", "techno", "trance", "dubstep", "electro", "dance"),
    "rock": ("hard rock", "classic rock", "heavy metal", "punk rock", "arena rock",
             "garage rock", "southern rock", "blues rock", "country rock", "folk rock",
             "psychedelic rock", "progressive rock", "rock and roll", "rock & roll",
             "rock", "metal", "punk", "grunge", "hardcore", "shoegaze", "blues"),
    "hiphop": ("hip hop", "hip-hop", "rap", "trap", "grime", "drill"),
    "indie": ("indie", "alternative", "lo-fi", "bedroom pop", "jangle"),
    "ambient": ("ambient", "downtempo", "chillout", "drone", "classical", "piano"),
    "jazz": ("jazz", "bossa", "swing", "bebop", "big band", "smooth jazz"),
    "house": ("house", "deep house", "nu disco", "tech house", "garage"),
    "rnb": ("r&b", "rnb", "neo soul", "soul", "motown"),
    "latin": ("latin", "reggaeton", "afrobeats", "salsa", "bachata", "cumbia"),
    "synthwave": ("synthwave", "retrowave", "synth pop", "synthpop", "outrun", "darkwave"),
    "folk": ("folk", "acoustic", "singer-songwriter", "post-rock", "americana", "bluegrass"),
}


def classify_genres(genres: list[str]) -> tuple[str | None, float]:
    """同曲风长词优先、跨曲风最长匹配裁决；返回 (preset, 得分)。"""
    scores: dict[str, float] = {}
    lengths: dict[str, int] = {}
    for raw in genres or []:
        genre = str(raw).strip().lower()
        if not genre:
            continue
        for preset, words in GENRE_KEYWORDS.items():
            for word in words:
                if word in genre:
                    value = len(word) / max(1, len(genre))
                    scores[preset] = max(scores.get(preset, 0.0), value)
                    lengths[preset] = max(lengths.get(preset, 0), len(word))
    if not scores:
        return None, 0.0
    ranked = sorted(scores.items(), key=lambda kv: kv[1], reverse=True)
    best, top = ranked[0]
    if len(ranked) > 1 and top - ranked[1][1] < MARGIN:
        second = ranked[1][0]
        if lengths.get(best, 0) <= lengths.get(second, 0):
            return None, top  # 真正模糊 → 交给 DSP 兜底
        # 命中词明显更具体（如 hard rock 10 > rock 4）→ 采信明确流派，不落 indie
    return best, top


def classify_dsp(bpm: float, low_ratio: float) -> str:
    """按估算 BPM 与低频占比兜底。"""
    if bpm <= 0:
        return DEFAULT_PRESET
    if bpm >= 124 and low_ratio >= 0.45:
        return "edm"
    if low_ratio >= 0.55 and 78 <= bpm <= 105:
        return "hiphop"
    if low_ratio >= 0.42 and bpm < 110:
        return "funk"
    if bpm >= 118 and low_ratio >= 0.30:
        return "rock"
    if bpm <= 90 and low_ratio < 0.35:
        return "ambient"
    return "indie"
