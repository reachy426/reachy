"""Publish fresh drum transients for Home, independently of robot motion."""
from __future__ import annotations

from math import exp, inf

from motion.drum_events import Features

_WEIGHTS = {"kick": 0.72, "snare": 1.0, "tom": 0.90}


class StageBeats:
    def __init__(self, emit) -> None:
        self._emit = emit
        self._seq = -1
        self._seen: dict[str, float] = {}
        self._active = False
        self._peak = 0.0
        self._peak_at = self._accent_at = -inf

    def __call__(self, features: Features | None, now: float, *, active: bool) -> None:
        enabled = active and features is not None and not features.paused
        if self._active and not enabled:
            self._emit("music_beat", reset=True)
            self._peak = 0.0
            self._accent_at = -inf
        self._active = enabled
        if features is None or features.seq == self._seq:
            return
        self._seq = features.seq
        hits: dict[str, float] = {}
        if features.events:
            # RT snapshots retain recent events; use onsets, not their repeated velocity tails.
            for event in features.events:
                kind = event.drum_class
                if kind in _WEIGHTS and event.t > self._seen.get(kind, -inf):
                    self._seen[kind] = event.t
                    hits[kind] = max(hits.get(kind, 0.0), event.velocity)
        else:
            hits = {kind: features.velocity(kind) for kind in _WEIGHTS}
        if not enabled or not hits:
            return
        kick = hits.get("kick", 0.0)
        strongest = max(velocity * _WEIGHTS[kind] for kind, velocity in hits.items())
        # Follow the strongest recent accents, not every drum. Prefer snare at similar velocity.
        self._peak = max(strongest, self._peak * exp(-(now - self._peak_at) / 4.0))
        self._peak_at = now
        accent = 0.0
        if strongest >= max(0.30, self._peak * 0.88) and now - self._accent_at >= 0.34:
            self._accent_at = now
            accent = strongest
        if kick > 0 or accent > 0:
            self._emit("music_beat", kick=kick, accent=accent)
