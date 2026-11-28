"""Several microphones: who they are, which source each one gets, how each is read.

With the `microphones` option empty the App listens to one microphone the way it
always did. With microphones listed, each gets a listener of its own, a name that
is written into its events, and its own sensors in Home Assistant.

No Home Assistant and no model here. The tests load this module alone.
"""
from __future__ import annotations

import re
import subprocess
import threading
from typing import Any, Callable

MAIN = "main"            # the id of the one microphone when none are listed


def slug(name: str) -> str:
    """A name as an id: lower-case letters, digits and underscores."""
    return re.sub(r"[^a-z0-9]+", "_", str(name).lower()).strip("_")[:32]


def _int(value: Any, low: int, high: int) -> int:
    try:
        return max(low, min(high, int(value or 0)))
    except (TypeError, ValueError):
        return low


def mic_list(opts: dict) -> list[dict[str, Any]]:
    """The microphones to listen to, from the options.

    Each: id, name, device (part of the source's name; "" = any), volume (0 =
    leave it), gain_db, cameras (None = the usual ones), listed (False for the
    one implied microphone), first (its values also go to the App's own sensors).
    Entries without a usable name, or with a name already taken, are skipped.
    """
    mics: list[dict[str, Any]] = []
    for entry in opts.get("microphones") or []:
        if not isinstance(entry, dict):
            continue
        name = str(entry.get("name") or "").strip()
        ident = slug(name)
        if not ident or ident == MAIN or any(m["id"] == ident for m in mics):
            continue
        cams = entry.get("cameras")
        cams = [str(c).strip().lower() for c in cams if str(c).strip()] if isinstance(cams, list) else None
        mics.append({"id": ident, "name": name, "device": str(entry.get("device") or "").strip(),
                     "volume": _int(entry.get("volume"), 0, 150), "gain_db": _int(entry.get("gain_db"), 0, 40),
                     "cameras": cams or None, "listed": True, "first": not mics})
    if mics:
        return mics
    return [{"id": MAIN, "name": "", "device": str(opts.get("device") or "").strip(),
             "volume": _int(opts.get("microphone_volume"), 0, 150),
             "gain_db": _int(opts.get("gain_db"), 0, 40),
             "cameras": None, "listed": False, "first": True}]


def match_source(sources: dict[str, int], wanted: str, taken: set[str]) -> str | None:
    """The source for one LISTED microphone: the first free one whose name has
    `wanted` in it (any free one when `wanted` is empty). Never a source another
    microphone listens to, and never a different one than was asked for."""
    for name in sources:
        if name not in taken and (not wanted or wanted.lower() in name.lower()):
            return name
    return None


class Claims:
    """Which source each microphone is listening to, so no two take the same one."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._held: dict[str, str] = {}

    def take(self, mic_id: str, sources: dict[str, int], wanted: str) -> str | None:
        with self._lock:
            self._held.pop(mic_id, None)
            source = match_source(sources, wanted, set(self._held.values()))
            if source is not None:
                self._held[mic_id] = source
            return source

    def release(self, mic_id: str) -> None:
        with self._lock:
            self._held.pop(mic_id, None)


class Stamps:
    """Event names (one per second) that two microphones never share."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._owner: dict[str, str] = {}

    def take(self, mic_id: str, stamp: str, bump: Callable[[str], str]) -> str:
        """`stamp` if it is free or already this microphone's, else the next free one
        (`bump` gives the name one second later)."""
        with self._lock:
            while self._owner.get(stamp, mic_id) != mic_id:
                stamp = bump(stamp)
            self._owner[stamp] = mic_id
            for old in sorted(self._owner)[:-200]:
                del self._owner[old]
            return stamp


class Requests:
    """The Record button: one request for each microphone, taken once."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._waiting: set[str] = set()

    def ask(self, mic_ids: list[str]) -> None:
        with self._lock:
            self._waiting.update(mic_ids)

    def take(self, mic_id: str) -> bool:
        with self._lock:
            if mic_id in self._waiting:
                self._waiting.discard(mic_id)
                return True
            return False

    def waiting(self) -> set[str]:
        with self._lock:
            return set(self._waiting)


class Recorder:
    """One microphone read through the audio service's own recorder (`parec`),
    which is told the source by name - so several can record at once.

    read() gives exactly the frames asked for, or raises OSError when the
    recorder ended (the microphone was unplugged).
    """

    def __init__(self, source: str, rate: int, channels: int, popen: Callable = subprocess.Popen) -> None:
        self.frame = 2 * channels
        self.proc = popen(
            ["parec", f"--device={source}", "--format=s16le", f"--rate={rate}",
             f"--channels={channels}", "--latency-msec=20", "--client-name=Sound Sentry"],
            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)

    def read(self, frames: int, **_ignored: Any) -> bytes:
        want = frames * self.frame
        data = self.proc.stdout.read(want)
        if data is None or len(data) < want:
            raise OSError("the recorder stopped")
        return data

    def close(self) -> None:
        try:
            self.proc.kill()
            self.proc.wait(timeout=5)
        except Exception:  # noqa: BLE001 - it is going away either way
            pass


def mic_discovery(mics: list[dict[str, Any]], base: str) -> dict[str, dict[str, Any]]:
    """MQTT discovery for the listed microphones: three sensors each."""
    out: dict[str, dict[str, Any]] = {}
    for mic in mics:
        if not mic.get("listed"):
            continue
        ident, name = mic["id"], mic["name"]
        topic = f"{base}/mic/{ident}"
        out[f"sensor/sound_sentry/mic_{ident}_microphone/config"] = {
            "name": f"{name} microphone", "unique_id": f"sound_sentry_mic_{ident}_microphone",
            "state_topic": f"{topic}/microphone", "entity_category": "diagnostic", "icon": "mdi:microphone"}
        out[f"sensor/sound_sentry/mic_{ident}_level/config"] = {
            "name": f"{name} input level", "unique_id": f"sound_sentry_mic_{ident}_level",
            "state_topic": f"{topic}/level", "unit_of_measurement": "dB", "state_class": "measurement",
            "icon": "mdi:microphone-settings"}
        out[f"sensor/sound_sentry/mic_{ident}_probability/config"] = {
            "name": f"{name} bark probability", "unique_id": f"sound_sentry_mic_{ident}_probability",
            "state_topic": f"{topic}/probability", "unit_of_measurement": "%", "state_class": "measurement",
            "icon": "mdi:dog"}
    return out


def gone_topics(before: list[str], mics: list[dict[str, Any]]) -> list[str]:
    """Discovery topics of microphones that were listed last time and are not now."""
    now = {m["id"] for m in mics if m.get("listed")}
    return [f"sensor/sound_sentry/mic_{ident}_{what}/config"
            for ident in before if ident not in now for what in ("microphone", "level", "probability")]
