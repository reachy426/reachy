"""官方录音动作：情绪库 / 舞蹈库一次性播放，不放配音，播完交还 mixer。"""
from __future__ import annotations

import json
import random
from pathlib import Path

from motion.mood_pool import pick_heard

_ROOT = Path(__file__).parent
EMOTIONS = {row["name"]: row for row in json.loads((_ROOT / "emotions.json").read_text())}
DANCES = {row["name"]: row for row in json.loads((_ROOT / "dances.json").read_text())}
_REPOS = {
    "emotions": "pollen-robotics/reachy-mini-emotions-library",
    "dances": "pollen-robotics/reachy-mini-dances-library",
}
TAG_MOVE = {
    "nod": "yes1", "agree": "yes1", "shake": "no1", "laugh": "laughing1",
    "surprise": "surprised1", "think": "thoughtful1", "shy": "shy1",
    "curious": "curious1", "doze": "tired1", "perk": "enthusiastic1", "tilt": "attentive1",
}
# SenseVoice 情绪 → 候选池（随机取，规则见 motion/mood_pool.py）
HEARD_MOVE = {emotion: True for emotion in
              ("happy", "sad", "angry", "fearful", "disgusted", "surprised", "neutral")}


def catalog_tag(text: str) -> tuple[str, str] | None:
    """`[move:amazed1]` / `[dance:chicken_peck]`，名字必须在库里。"""
    for kind, table, key in (("emotions", EMOTIONS, "move"), ("dances", DANCES, "dance")):
        needle = f"[{key}:"
        start = text.find(needle)
        if start < 0:
            continue
        end = text.find("]", start)
        name = text[start + len(needle):end].strip() if end > start else ""
        if name in table:
            return kind, name
    return None


class MovePlayer:
    def __init__(self) -> None:
        self._want: tuple[str, str] | None = None
        self._active = None
        self._rng = random.Random(11)
        self._heard_last: str | None = None
        self._cache: dict[tuple[str, str], object] = {}

    def request(self, kind: str, name: str, *, replace: bool = False) -> bool:
        table = EMOTIONS if kind == "emotions" else DANCES
        if name not in table or (self._active is not None and not replace):
            return False
        if replace:
            self._active = None
        self._want = (kind, name)
        print(f"[MOVE] {kind}/{name}：{table[name]['description']}", flush=True)
        return True

    def request_tag(self, action: str) -> bool:
        name = TAG_MOVE.get(action)
        return bool(name) and self.request("emotions", name)

    def cancel(self) -> None:
        self._want = self._active = None

    def request_heard(self, emotion: str | None) -> bool:
        """听到的情绪：同类候选里随机挑一条，避开上次那条。"""
        if (emotion or "") not in HEARD_MOVE:
            return False
        name = pick_heard(emotion, self._rng, self._heard_last)
        if not name or not self.request("emotions", name):
            return False
        self._heard_last = name
        return True

    def _load(self, kind: str, name: str):
        key = (kind, name)
        if key in self._cache:
            return self._cache[key]
        from huggingface_hub import hf_hub_download
        from reachy_mini.motion.recorded_move import RecordedMove

        path = hf_hub_download(_REPOS[kind], f"{name}.json", repo_type="dataset")
        move = RecordedMove(json.loads(Path(path).read_text()), sound_path=None)
        self._cache[key] = move
        return move

    def sample(self, now: float):
        """返回 (head, antennas, body_yaw) 或 None。加载放锁外的调用方线程，单帧失败则放弃。"""
        if self._active is None and self._want is not None:
            kind, name = self._want
            self._want = None
            try:
                move = self._load(kind, name)
            except Exception as exc:  # noqa: BLE001
                print(f"[MOVE] 加载失败 {kind}/{name}：{exc}", flush=True)
                return None
            self._active = (move, now)
        if self._active is None:
            return None
        move, t0 = self._active
        elapsed = now - t0
        if elapsed >= move.duration:
            self._active = None
            print("[MOVE] 播完，交还 mixer", flush=True)
            return None
        try:
            return move.evaluate(min(elapsed, move.timestamps[-1] - 1e-3))
        except Exception as exc:  # noqa: BLE001
            print(f"[MOVE] 采样失败：{exc}", flush=True)
            self._active = None
            return None
