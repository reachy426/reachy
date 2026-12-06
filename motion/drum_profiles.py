"""motion/drum_profiles.py — 8 大混音母类：鼓件频段、门限、死区与干扰切除。

Spotify 微流派先归并到 edm / hiphop / rock / metal / funk / rnb / pop / acoustic，
由 AudioDsp 切混音模板：每类给 6 个鼓件频段（kick、kick_click、tom、snare_body、
snare_snap、hihat）、各自触发门限与死区 ms，并列出要切除的干扰频段
（cut），避免 808 拖尾、吉他墙、合成器铺底把人声/鼓点掩蔽掉。
"""

from __future__ import annotations

from dataclasses import dataclass

CHANNELS = ("kick", "kick_click", "tom", "snare_body", "snare_snap", "hihat")
DEFAULT = "pop"
# 同票时的特异性顺序（spec §6.4）：越靠前越具体，平票时优先
PRIORITY = ("metal", "edm", "hiphop", "funk", "rnb", "rock", "acoustic", "pop")


@dataclass(frozen=True)
class Profile:
    name: str
    bands: dict[str, tuple[float, float]]     # 鼓件 → (lo Hz, hi Hz)
    thr: dict[str, float]                    # 鼓件 → 独立突刺门限
    dead_ms: dict[str, float]                # 鼓件 → 点火死区（毫秒）
    cut: tuple[tuple[float, float], ...]     # 干扰切除频段


def _mk(name: str, bands, thr, dead, cut) -> Profile:
    return Profile(name, dict(zip(CHANNELS, bands)), dict(zip(CHANNELS, thr)),
                   dict(zip(CHANNELS, dead)), cut)


# 频段顺序与 CHANNELS 一致：kick, kick_click, tom, snare_body, snare_snap, hihat
PROFILES: dict[str, Profile] = {
    "edm": _mk("edm",
               ((48, 105), (2200, 3500), (120, 250), (170, 270), (2300, 4500), (4800, 7800)),
               (1.45, 1.30, 1.20, 1.40, 1.25, 1.15),
               (60, 45, 60, 55, 45, 40),
               ((250, 900),)),                       # 合成器铺底
    "hiphop": _mk("hiphop",
                  ((38, 95), (1800, 3200), (110, 240), (150, 260), (2200, 4300), (4600, 7600)),
                  (1.40, 1.30, 1.20, 1.35, 1.25, 1.15),
                  (70, 50, 65, 60, 50, 40),
                  ((0, 65),)),                        # 808 拖尾
    "rock": _mk("rock",
                ((55, 105), (2000, 3400), (130, 260), (165, 275), (2300, 4600), (5000, 7900)),
                (1.50, 1.35, 1.25, 1.45, 1.30, 1.20),
                (65, 45, 60, 60, 45, 45),
                ((300, 1800),)),                      # 吉他墙
    "metal": _mk("metal",
                 ((60, 120), (2100, 3600), (140, 280), (175, 290), (2400, 4800), (5200, 7900)),
                 (1.50, 1.35, 1.25, 1.45, 1.30, 1.20),
                 (55, 40, 55, 55, 40, 35),
                 ((280, 2800),)),                     # 失真吉他 + 贝司墙
    "funk": _mk("funk",
                ((60, 110), (2100, 3500), (130, 255), (165, 270), (2300, 4600), (5000, 7900)),
                (1.45, 1.30, 1.20, 1.40, 1.25, 1.15),
                (60, 45, 55, 55, 45, 35),
                ((350, 1500),)),                      # 人声/键盘中频
    "rnb": _mk("rnb",
               ((45, 100), (1900, 3300), (115, 240), (155, 265), (2200, 4400), (4700, 7700)),
               (1.40, 1.30, 1.20, 1.35, 1.25, 1.15),
               (70, 50, 65, 60, 50, 45),
               ((280, 1000),)),                       # 人声铺底
    "pop": _mk("pop",
               ((55, 105), (2000, 3400), (125, 250), (160, 270), (2250, 4500), (4800, 7800)),
               (1.50, 1.35, 1.25, 1.45, 1.30, 1.20),
               (65, 45, 60, 55, 45, 40),
               ((300, 1200),)),                       # 人声主频
    "acoustic": _mk("acoustic",
                    ((60, 110), (1600, 3000), (120, 240), (150, 255), (2000, 4000), (4000, 7500)),
                    (1.55, 1.40, 1.30, 1.50, 1.35, 1.20),
                    (75, 55, 70, 65, 55, 50),
                    ((250, 1400),)),                  # 木吉他琴体 + 人声
}

# 微流派关键词 → 母类；最长命中优先（"dance pop" 里的 dance 赢过 pop）
ALIASES: dict[str, str] = {
    "edm": "edm", "dance": "edm", "electro": "edm", "techno": "edm", "trance": "edm",
    "house": "edm", "dubstep": "edm", "big room": "edm", "hardstyle": "edm",
    "future bass": "edm", "drum and bass": "edm", "synthwave": "edm", "retrowave": "edm",
    "hip hop": "hiphop", "hip-hop": "hiphop", "trap": "hiphop", "rap": "hiphop",
    "drill": "hiphop", "grime": "hiphop", "808": "hiphop", "phonk": "hiphop",
    "metal": "metal", "metalcore": "metal", "death metal": "metal", "thrash": "metal",
    "djent": "metal", "black metal": "metal", "nu metal": "metal",
    "rock": "rock", "grunge": "rock", "punk": "rock", "britpop": "rock",
    "garage rock": "rock", "indie rock": "rock", "alternative rock": "rock",
    "funk": "funk", "disco": "funk", "boogie": "funk", "groove": "funk", "p-funk": "funk",
    "r&b": "rnb", "rnb": "rnb", "soul": "rnb", "motown": "rnb", "neo soul": "rnb",
    "quiet storm": "rnb",
    "pop": "pop", "k-pop": "pop", "j-pop": "pop", "ballad": "pop", "boy band": "pop",
    "acoustic": "acoustic", "folk": "acoustic", "americana": "acoustic",
    "country": "acoustic", "bluegrass": "acoustic", "classical": "acoustic",
    "piano": "acoustic", "singer-songwriter": "acoustic",
}

# 已有 12 套曲风预设 → 母类（未列出的走 mother_class）
PRESET_CLASS: dict[str, str] = {
    "edm": "edm", "house": "edm", "synthwave": "edm", "hiphop": "hiphop",
    "rock": "rock", "metal": "metal", "funk": "funk", "rnb": "rnb",
    "pop": "pop", "indie": "rock", "ambient": "acoustic", "jazz": "rnb",
    "latin": "funk", "folk": "acoustic",
}


def mother_class(genres) -> str:
    """微流派列表 → 8 大母类；最长关键词优先，同票按 metal>edm>hiphop>…>pop。"""
    votes: dict[str, int] = {}
    for raw in genres or ():
        genre = str(raw).strip().lower()
        best, size = "", 0
        for word, name in ALIASES.items():
            if word in genre and len(word) > size:
                best, size = name, len(word)
        if best:
            votes[best] = votes.get(best, 0) + size
    if not votes:
        return DEFAULT
    return max(votes, key=lambda key: (votes[key], -PRIORITY.index(key)))


def profile_for(genre: str | None) -> Profile:
    """预设名 / 母类名 / 微流派关键词 → 混音模板。"""
    key = (genre or "").strip().lower()
    if key in PROFILES:
        return PROFILES[key]
    if key in PRESET_CLASS:
        return PROFILES[PRESET_CLASS[key]]
    return PROFILES.get(mother_class([key]), PROFILES[DEFAULT])
