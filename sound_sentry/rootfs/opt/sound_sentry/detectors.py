"""Deciding that a sound was heard, from the general model's scores.

The general model (YAMNet) gives every half second a score for each of its 521
classes. A sound from the catalog is one or more of those classes with a
threshold. This module turns the stream of scores into "this sound was just
heard": a sound is confirmed when enough of the last few looks were over its
threshold, and then not again for a while, so one cry is one event, not twenty.

Pure arithmetic: no audio, no model, no Home Assistant. The tests load it alone.
"""
from __future__ import annotations

from typing import Any, Sequence

# A sound is confirmed when HITS of the last LOOKS half-second looks were over its
# threshold; after that it stays quiet for QUIET seconds.
HITS, LOOKS, QUIET = 2, 3, 10.0
# The general model is only asked when the sound stands this far above the room's
# usual level: judging the room's own noise costs time and invents sounds.
GATE_DB = 10.0
FLOOR_DB = -55.0


def listening(sounds: Sequence[dict[str, Any]]) -> list[dict[str, Any]]:
    """The sounds the general model is watching for: switched on, with classes."""
    return [s for s in sounds if s.get("enabled") and s.get("source") == "general" and s.get("classes")]


def sound_score(sound: dict[str, Any], scores: Sequence[float], index: dict[str, int]) -> float:
    """A sound's score: the highest of its classes'."""
    return max((float(scores[index[c]]) for c in sound.get("classes") or [] if c in index), default=0.0)


def worth_asking(level_db: float, background_db: float | None) -> bool:
    """Whether the last half second stands out from the room enough to be judged."""
    if background_db is None:
        return False
    return level_db > background_db + GATE_DB and level_db > FLOOR_DB


class Watch:
    """Remembers the last few looks at every sound, and says which were just confirmed."""

    def __init__(self, hits: int = HITS, looks: int = LOOKS, quiet: float = QUIET) -> None:
        self.hits, self.looks, self.quiet = hits, looks, quiet
        self._recent: dict[str, list[bool]] = {}
        self._fired: dict[str, float] = {}

    def update(self, sounds: Sequence[dict[str, Any]], scores: Sequence[float],
               index: dict[str, int], now: float) -> list[tuple[dict[str, Any], float]]:
        """One look: the scores of the last second. Returns [(sound, score)] just confirmed."""
        confirmed = []
        wanted = {s["id"] for s in sounds}
        for stale in [k for k in self._recent if k not in wanted]:
            del self._recent[stale]
        for sound in sounds:
            score = sound_score(sound, scores, index)
            recent = self._recent.setdefault(sound["id"], [])
            recent.append(score >= float(sound.get("threshold", 0.3)))
            del recent[:-self.looks]
            if sum(recent) >= self.hits and now - self._fired.get(sound["id"], -1e9) >= self.quiet:
                self._fired[sound["id"]] = now
                recent.clear()
                confirmed.append((sound, score))
        return confirmed

    def miss(self, sounds: Sequence[dict[str, Any]]) -> None:
        """A look that was not worth asking the model about counts as "not heard"."""
        for sound in sounds:
            recent = self._recent.setdefault(sound["id"], [])
            recent.append(False)
            del recent[:-self.looks]


def sound_discovery(sounds: Sequence[dict[str, Any]], base: str) -> dict[str, dict[str, Any] | None]:
    """MQTT discovery for the catalog sounds: {config topic: config, or None to remove}.

    A sound that is switched on gets a "heard" sensor; one that is off, or not a
    catalog sound, has its sensor removed. The bark keeps its own older entities.
    """
    out: dict[str, dict[str, Any] | None] = {}
    for sound in sounds:
        if sound["id"] == "bark":
            continue
        topic = f"binary_sensor/sound_sentry/sound_{sound['id']}/config"
        if sound.get("enabled") and sound.get("source") == "general" and sound.get("classes"):
            out[topic] = {"name": sound["name"], "unique_id": f"sound_sentry_sound_{sound['id']}",
                          "device_class": "sound", "state_topic": f"{base}/sound/{sound['id']}",
                          "payload_on": "ON", "payload_off": "OFF"}
        else:
            out[topic] = None
    return out


def event_types(sounds: Sequence[dict[str, Any]]) -> list[str]:
    """Every kind the Home Assistant event entity can fire with."""
    return ["bark"] + [s["id"] for s in listening(sounds) if s["id"] != "bark"]
