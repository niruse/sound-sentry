"""Deciding that a sound was heard, from the general model's scores.

The general model (YAMNet) gives every half second a score for each of its 521
classes. A sound from the catalog is one or more of those classes with a
threshold. This module turns the stream of scores into "this sound was just
heard": a sound is confirmed when enough of the last few looks were over its
threshold, and then not again for a while, so one cry is one event, not twenty.

Pure arithmetic: no audio, no model, no Home Assistant. The tests load it alone.
"""
from __future__ import annotations

import datetime as dt
import json
import threading
from pathlib import Path
from typing import Any, Sequence

# A sound is confirmed when HITS of the last LOOKS half-second looks were over its
# threshold; after that it stays quiet for QUIET seconds.
HITS, LOOKS, QUIET = 2, 3, 10.0
# The general model is only asked when the sound stands this far above the room's
# usual level: judging the room's own noise costs time and invents sounds.
GATE_DB = 10.0
FLOOR_DB = -55.0


def listening(sounds: Sequence[dict[str, Any]], learned: Any = ()) -> list[dict[str, Any]]:
    """The sounds listened for with the general model: switched on, and either from
    its catalog (with classes) or one of your own that has been learned."""
    return [s for s in sounds if s.get("enabled") and (
        (s.get("source") == "general" and s.get("classes"))
        or (s.get("source") == "trained" and s["id"] in learned))]


def threshold_of(sound: dict[str, Any]) -> float:
    """The score a sound must reach. A learned sound's score is "how sure", so never under half."""
    threshold = float(sound.get("threshold", 0.3))
    return max(threshold, 0.5) if sound.get("source") == "trained" else threshold


def sound_score(sound: dict[str, Any], scores: Sequence[float], index: dict[str, int],
                own: dict[str, float] | None = None) -> float:
    """A sound's score: the highest of its classes', or its learned head's."""
    if sound.get("source") == "trained":
        return float((own or {}).get(sound["id"], 0.0))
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
               index: dict[str, int], now: float,
               own: dict[str, float] | None = None) -> list[tuple[dict[str, Any], float]]:
        """One look: the scores of the last second. Returns [(sound, score)] just confirmed."""
        confirmed = []
        wanted = {s["id"] for s in sounds}
        for stale in [k for k in self._recent if k not in wanted]:
            del self._recent[stale]
        for sound in sounds:
            score = sound_score(sound, scores, index, own)
            recent = self._recent.setdefault(sound["id"], [])
            recent.append(score >= threshold_of(sound))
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


def sound_discovery(sounds: Sequence[dict[str, Any]], base: str,
                    learned: Any = ()) -> dict[str, dict[str, Any] | None]:
    """MQTT discovery for the catalog sounds: {config topic: config, or None to remove}.

    A sound that is listened for (see listening) gets a "heard" sensor; one that is
    off, not learned yet, or bypassed has its sensor removed. The bark keeps its own older entities.
    """
    out: dict[str, dict[str, Any] | None] = {}
    for sound in sounds:
        if sound["id"] == "bark":
            continue
        topic = f"binary_sensor/sound_sentry/sound_{sound['id']}/config"
        if listening([sound], learned) and not sound.get("ignore"):
            out[topic] = {"name": sound["name"], "unique_id": f"sound_sentry_sound_{sound['id']}",
                          "device_class": "sound", "state_topic": f"{base}/sound/{sound['id']}",
                          "payload_on": "ON", "payload_off": "OFF"}
        else:
            out[topic] = None
    return out


def event_types(sounds: Sequence[dict[str, Any]], learned: Any = ()) -> list[str]:
    """Every kind the Home Assistant event entity can fire with."""
    return ["bark"] + [s["id"] for s in listening(sounds, learned)
                       if s["id"] != "bark" and not s.get("ignore")]


# With a bypassed sound switched on, a bark waits this long before it is announced. Then
# the general model is shown the second with the bark in its middle: only when that
# second itself is the bypassed sound is the bark dropped. Other barks are announced.
BYPASS_WAIT = 0.5
BYPASS_AROUND = 3.0       # no "loud sound" / "almost a bark" clip this close to a bypassed one, seconds


def same_sound(sounds: Sequence[dict[str, Any]], scores: Sequence[float], index: dict[str, int],
               own: dict[str, float] | None = None) -> tuple[dict[str, Any], float] | None:
    """The bypassed sound that one second of sound is, by its own threshold: (sound,
    score) of the surest, or None when the second is none of them."""
    best = None
    for sound in sounds:
        if not sound.get("ignore"):
            continue
        score = sound_score(sound, scores, index, own)
        if score >= threshold_of(sound) and (best is None or score > best[1]):
            best = (sound, score)
    return best


# The bark model takes any sharp loud sound for a bark - a thunder clap among them. So,
# when "reject_thunder" is on, every bark waits BYPASS_WAIT and the second around it is
# shown to the general model: when that second is thunder (or a bang like it) more than
# it is a dog, the bark is kept as a clip but not announced.
NOT_DOG = ("Thunder", "Thunderstorm", "Explosion", "Boom", "Fireworks", "Firecracker",
           "Gunshot, gunfire", "Rumble")
NOT_DOG_MIN = 0.2          # the general model must be at least this sure of the thunder
DOG_CLASSES = ("Dog", "Bark", "Yip", "Howl", "Bow-wow", "Growling", "Whimper (dog)")


def not_a_dog(scores: Sequence[float], index: dict[str, int],
              minimum: float = NOT_DOG_MIN) -> tuple[str, float] | None:
    """(class, score) when one second of sound is thunder or a bang rather than a dog:
    the surest of NOT_DOG, at least `minimum`, and above every dog class. Else None."""
    def score(name: str) -> float:
        return float(scores[index[name]]) if name in index else 0.0
    best = max(NOT_DOG, key=score)
    dog = max(score(n) for n in DOG_CLASSES)
    if score(best) >= minimum and score(best) > dog:
        return best, round(score(best), 2)
    return None


# People talking, a television, music: the bark model takes much of it for a bark (seen
# 11-12 Dec 2026: 35 of 36 evening "barks" were talk and music). With "reject_voices"
# on, a bark is not announced when the second around it is clearly speech or music and
# hardly a dog. Measured on the labelled clips of 28 Nov - 12 Dec: 0 of 20 real barks
# lost, 11 of 22 wrong ones caught. Real barks reached speech 0.33 and music 0.26.
SPEECH = ("Speech", "Child speech, kid speaking", "Conversation", "Narration, monologue",
          "Babbling", "Shout", "Laughter", "Chatter", "Crowd", "Whispering", "Yell",
          "Children shouting")
MUSIC = ("Music", "Singing", "Musical instrument", "Choir", "Opera", "Pop music",
         "Television", "Radio")
SPEECH_MIN, MUSIC_MIN = 0.4, 0.33
DOG_MAX = 0.2              # a second the general model hears as a dog this much is kept


def voices(scores: Sequence[float], index: dict[str, int]) -> tuple[str, float] | None:
    """(class, score) when one second is speech or music and hardly a dog. Else None."""
    def score(name: str) -> float:
        return float(scores[index[name]]) if name in index else 0.0
    if max(score(n) for n in DOG_CLASSES) >= DOG_MAX:
        return None
    talk, tune = max(SPEECH, key=score), max(MUSIC, key=score)
    for name, least in sorted(((talk, SPEECH_MIN), (tune, MUSIC_MIN)), key=lambda x: -score(x[0])):
        if score(name) >= least:
            return name, round(score(name), 2)
    return None


class NearMiss:
    """A bark the model almost confirmed: a window well up towards the threshold that
    no event followed. Such a moment is kept as a clip, so a missed bark can be heard,
    labelled, and the threshold judged by real sound.

    heard() is told every window's probability; confirmed() when a bark event was made;
    due() answers once, a second after the first high window, with the highest
    probability seen - or None when an event took the moment, a clip is being
    collected, or the last near miss was under a minute ago.
    """
    SHARE = 0.68          # of the threshold: 0.6 for the default 0.88
    WAIT = 1.0            # seconds a confirmation is given to arrive
    APART = 60.0          # seconds between two near misses

    def __init__(self, threshold: float) -> None:
        self.level = round(threshold * self.SHARE, 2)
        self.wait = self.WAIT
        self.at, self.p, self.last = 0.0, 0.0, 0.0

    def heard(self, p: float, now: float) -> None:
        if p >= self.level:
            if not self.at:
                self.at = now
            self.p = max(self.p, p)

    def confirmed(self) -> None:
        self.at, self.p = 0.0, 0.0

    def due(self, now: float, last_event_at: float, busy: bool) -> float | None:
        if not self.at or now - self.at < self.wait:
            return None
        at, p = self.at, self.p
        self.at, self.p = 0.0, 0.0
        if busy or last_event_at >= at or now - self.last < self.APART:
            return None
        self.last = now
        return p


class DayCount:
    """How many times something happened today, kept in a file so that a restart
    of the App does not start the day's count again. One count for all microphones."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self._lock = threading.Lock()
        self.day, self.count = "", 0
        try:
            kept = json.loads(path.read_text())
            self.day, self.count = str(kept["day"]), max(0, int(kept["count"]))
        except (OSError, ValueError, KeyError, TypeError):
            pass

    def take(self, limit: int, today: str | None = None) -> bool:
        """One more, if today's count is still under the limit."""
        today = today or dt.date.today().isoformat()
        with self._lock:
            if self.day != today:
                self.day, self.count = today, 0
            if self.count >= limit:
                return False
            self.count += 1
            try:
                self.path.parent.mkdir(parents=True, exist_ok=True)
                self.path.write_text(json.dumps({"day": self.day, "count": self.count}))
            except OSError:
                pass
            return True
