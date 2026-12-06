"""motion/mood_pool.py — 从官方情绪/舞蹈库里挑动作：说听到的情绪，或闲时随机。

SenseVoice 只给 7 个情绪大类，官方库有 87 条情绪 + 19 条舞蹈。这里把每类映射到
多条候选（随机取一条，避免每次同一动作），再留一份"安全白名单"给闲时自娱。
白名单刻意排除敌意/恐惧/濒死类（rage1、furious1、fear1、scared1、dying1、
go_away1、reprimand*、no1…），闲时不该突然发火或吓人。
"""
from __future__ import annotations

import random

# SenseVoice 标签 → 情绪库候选（名字必须存在于 motion/emotions.json）
HEARD: dict[str, tuple[str, ...]] = {
    "happy": ("cheerful1", "laughing1", "laughing2", "enthusiastic1", "success1",
              "proud1", "dance1"),
    "sad": ("sad1", "sad2", "downcast1", "resigned1", "lonely1"),
    "angry": ("rage1", "furious1", "frustrated1", "irritated1", "no1"),
    "fearful": ("fear1", "scared1", "anxiety1", "uncomfortable1"),
    "disgusted": ("disgusted1", "contempt1", "displeased1", "oops1"),
    "surprised": ("surprised1", "surprised2", "amazed1", "confused1", "uncertain1"),
    "neutral": ("attentive1", "attentive2", "understanding1", "understanding2"),
}

# 闲时自娱：安全、不吓人、不敌意
POSITIVE = ("cheerful1", "enthusiastic1", "enthusiastic2", "laughing1", "laughing2",
            "success1", "success2", "proud1", "proud2", "welcoming1", "welcoming2",
            "grateful1", "helpful1", "helpful2", "electric1", "amazed1", "yes1",
            "loving1", "relief1", "relief2", "calming1", "serenity1", "proud3")
NEUTRAL = ("attentive1", "attentive2", "curious1", "inquiring1", "inquiring2",
           "thoughtful1", "thoughtful2", "understanding1", "understanding2",
           "surprised1", "surprised2", "confused1", "uncertain1", "oops1", "oops2",
           "shy1", "come1", "yes_sad1", "dance2", "dance3",
           "incomprehensible2", "inquiring3")
QUIET = ("downcast1", "sad1", "tired1", "resigned1", "boredom1", "boredom2",
         "indifferent1", "displeased1", "displeased2", "irritated1", "irritated2",
         "impatient1", "impatient2", "exhausted1", "lost1", "no_sad1", "uncomfortable1")
IDLE_DANCES = ("chicken_peck", "chin_lead", "dizzy_spin", "groovy_sway_and_roll",
               "head_tilt_roll", "neck_recoil", "pendulum_swing", "polyrhythm_combo",
               "sharp_side_tilt", "side_glance_flick", "side_to_side_sway", "simple_nod",
               "stumble_and_recover", "uh_huh_tilt", "yeah_nod")
DANCE_CHANCE = 0.25   # 精力高时插一段短编舞
AROUSAL_DANCE = 0.62


def pick_heard(emotion: str | None, rng: random.Random | None = None,
               last: str | None = None) -> str | None:
    """听到的情绪 → 一条候选；避开上一次用过的那条。"""
    pool = HEARD.get((emotion or "").strip().lower())
    if not pool:
        return None
    choices = [name for name in pool if name != last] or list(pool)
    return (rng or random).choice(choices)


def idle_pool(valence: float) -> tuple[str, ...]:
    """情绪基线决定闲时偏哪一档：开心多晃、低落安静、其余中性探索。"""
    if valence >= 0.25:
        return POSITIVE
    if valence <= -0.25:
        return QUIET
    return NEUTRAL


def pick_idle(rng: random.Random, *, valence: float = 0.0, arousal: float = 0.5,
              last: str | None = None, music_on: bool = False) -> tuple[str, str]:
    """返回 (kind, name)：随机小动作，偶尔一段短编舞。"""
    pool = idle_pool(valence)
    if arousal >= AROUSAL_DANCE and not music_on and rng.random() < DANCE_CHANCE:
        choices = [n for n in IDLE_DANCES if n != last] or list(IDLE_DANCES)
        return "dances", rng.choice(choices)
    choices = [n for n in pool if n != last] or list(pool)
    return "emotions", rng.choice(choices)
