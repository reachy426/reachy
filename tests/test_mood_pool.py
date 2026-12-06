"""情绪/舞蹈库挑选手册：名字都在目录里、SenseVoice 每类都有候选、闲时池安全。"""
import json
import random
import unittest
from pathlib import Path

from brain.stt_sensevoice import _EMO
from motion.affect import Affect
from motion.life_moves import apply
from motion.mood_pool import (
    HEARD,
    IDLE_DANCES,
    NEUTRAL,
    POSITIVE,
    QUIET,
    idle_pool,
    pick_heard,
    pick_idle,
)
from motion.player import MovePlayer

_ROOT = Path(__file__).resolve().parents[1]
_EMOTIONS = {row["name"] for row in json.loads((_ROOT / "motion/emotions.json").read_text())}
_DANCES = {row["name"] for row in json.loads((_ROOT / "motion/dances.json").read_text())}
_HOSTILE = {"rage1", "furious1", "fear1", "scared1", "anxiety1", "disgusted1", "dying1",
            "go_away1", "reprimand1", "reprimand2", "reprimand3", "no1", "no_excited1"}


class CatalogTest(unittest.TestCase):
    def test_every_name_exists_in_catalog(self):
        for emotion, pool in HEARD.items():
            for name in pool:
                self.assertIn(name, _EMOTIONS, f"{emotion}:{name}")
        for name in (*POSITIVE, *NEUTRAL, *QUIET):
            self.assertIn(name, _EMOTIONS, name)
        for name in IDLE_DANCES:
            self.assertIn(name, _DANCES, name)

    def test_every_sensevoice_label_has_candidates(self):
        self.assertEqual(set(HEARD), set(_EMO.values()))

    def test_idle_pools_are_safe(self):
        for name in (*POSITIVE, *NEUTRAL, *QUIET):
            self.assertNotIn(name, _HOSTILE, name)
        self.assertNotIn("mini-deep-sleep", POSITIVE + NEUTRAL + QUIET)

    def test_coverage_beats_old_single_mapping(self):
        used = {name for pool in HEARD.values() for name in pool}
        used |= set(POSITIVE) | set(NEUTRAL) | set(QUIET)
        self.assertGreaterEqual(len(used), 70)
        self.assertGreaterEqual(len(IDLE_DANCES), 14)


class PickTest(unittest.TestCase):
    def test_heard_pool_avoids_repeat(self):
        rng = random.Random(1)
        first = pick_heard("happy", rng)
        self.assertIn(first, HEARD["happy"])
        for _ in range(10):
            self.assertNotEqual(pick_heard("happy", rng, first), first)
        self.assertIsNone(pick_heard("neutral-ish", rng))
        self.assertIsNone(pick_heard(None, rng))

    def test_idle_pool_follows_valence(self):
        self.assertEqual(idle_pool(0.6), POSITIVE)
        self.assertEqual(idle_pool(-0.6), QUIET)
        self.assertEqual(idle_pool(0.0), NEUTRAL)

    def test_idle_pick_can_offer_dance_when_excited(self):
        rng = random.Random(4)
        kinds = {pick_idle(rng, arousal=0.95)[0] for _ in range(80)}
        self.assertIn("dances", kinds)
        quiet = {pick_idle(rng, valence=-0.5, arousal=0.2)[0] for _ in range(20)}
        self.assertEqual(quiet, {"emotions"})


class _State:
    def __init__(self, name: str) -> None:
        self.name = name


class IdleMoveTest(unittest.TestCase):
    def _fsm(self, idle_sec=60.0):
        affect = Affect(doze_after=10_000, now=0.0)
        affect._touch_at = -idle_sec
        affect.update(0.0)
        assert affect.idle >= 20.0
        return type("F", (), {"affect": affect, "moves": MovePlayer(),
                              "state": _State("IDLE")})()

    def test_idle_schedules_a_library_move(self):
        fsm = self._fsm()
        apply(fsm, 100.0, face=object(), idle=True, music_on=False)
        self.assertIsNotNone(fsm.moves._want)
        self.assertIsNotNone(getattr(fsm, "_next_idle_move", None))
        self.assertIsNotNone(fsm.moves._want[1])

    def test_no_idle_move_without_audience_or_while_busy(self):
        fsm = self._fsm()
        apply(fsm, 100.0, face=None, idle=True, music_on=False)
        self.assertIsNone(fsm.moves._want)
        fsm.state = _State("SPEAKING")
        apply(fsm, 100.0, face=object(), idle=False, music_on=False)
        self.assertIsNone(fsm.moves._want)
        fsm.state = _State("IDLE")
        apply(fsm, 100.0, face=object(), idle=True, music_on=True)
        self.assertIsNone(fsm.moves._want)

    def test_cooldown_blocks_immediate_repeat(self):
        fsm = self._fsm()
        apply(fsm, 100.0, face=object(), idle=True, music_on=False)
        self.assertIsNotNone(fsm.moves._want)
        fsm.moves.cancel()
        apply(fsm, 101.0, face=object(), idle=True, music_on=False)
        self.assertIsNone(fsm.moves._want)


class PlayerHeardTest(unittest.TestCase):
    def test_request_heard_uses_pool_and_skips_repeat(self):
        player = MovePlayer()
        self.assertTrue(player.request_heard("happy"))
        first = player._heard_last
        self.assertIn(first, HEARD["happy"])
        player.cancel()
        self.assertTrue(player.request_heard("happy"))
        self.assertNotEqual(player._heard_last, first)
        self.assertFalse(player.request_heard("neutral-ish"))


if __name__ == "__main__":
    unittest.main()
