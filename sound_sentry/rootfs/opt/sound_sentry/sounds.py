"""The kinds of sound the App knows about -- data, not code.

A "sound" is one entry: an id, a name, and who recognises it:

  original   the bark model of the original project (only "bark");
  general    YAMNet's own classes, picked from its catalog of 521 -- no training;
  trained    a sound of your own: named freely, learned from the clips you label.

The list lives in one JSON file that the App's page edits, so a sound is added by
naming it, not by changing the program. Every sound is also a label an event can
be given, plus "other" for everything that is none of them.

Nothing here imports the audio code or Home Assistant, so the tests load it alone.
"""
from __future__ import annotations

import hashlib
import json
import re
import threading
from pathlib import Path
from typing import Any

SOURCES = ("original", "general", "trained")
OTHER = "other"                      # the label for "none of the sounds"
# Labels written by earlier versions, and what they mean now.
LEGACY_LABELS = {"not_bark": OTHER}
ID_RE = re.compile(r"^[a-z][a-z0-9_]{1,31}$")
CAMERA_RE = re.compile(r"^camera\.[a-z0-9_]+$")
RESERVED = {OTHER, "not_bark", "unknown", "manual", "near", "all", "none"}

DEFAULTS: list[dict[str, Any]] = [
    {"id": "bark", "name": "Dog bark", "source": "original", "enabled": True,
     "classes": ["Dog", "Bark", "Yip", "Howl", "Bow-wow", "Growling", "Whimper (dog)"]},
    {"id": "baby_cry", "name": "Baby crying", "source": "general", "enabled": False,
     "classes": ["Baby cry, infant cry", "Crying, sobbing", "Whimper", "Wail, moan"]},
]


def slug(name: str) -> str:
    """An id out of a name: "Door bell!" -> "door_bell". Empty when nothing is left.

    Ids are plain lower-case Latin letters and digits (they go into MQTT topics and
    file contents). A name with letters of another alphabet - Hebrew, Russian... -
    cannot be spelled that way, so it gets an id made from the name itself: the
    same name always gives the same id, and two names never share one.
    """
    name = (name or "").strip().lower()
    if any(ch.isalnum() and not ch.isascii() for ch in name):
        return "s_" + hashlib.sha1(name.encode("utf-8")).hexdigest()[:10]  # noqa: S324 - a name, not a secret
    text = re.sub(r"[^a-z0-9]+", "_", name).strip("_")
    if text and not text[0].isalpha():
        text = "s_" + text
    return text[:32]


class Sounds:
    """The list of sounds, kept in a JSON file. Safe to use from several threads."""

    def __init__(self, path: Path, catalog: list[str] | None = None) -> None:
        self.path = path
        self.catalog = list(catalog or [])          # YAMNet's class names, for "general"
        self._lock = threading.Lock()
        self._sounds: list[dict[str, Any]] = []
        self.load()

    # -- reading ---------------------------------------------------------------------
    def load(self) -> None:
        try:
            stored = json.loads(self.path.read_text())
            stored = stored if isinstance(stored, list) else []
        except (OSError, ValueError):
            stored = []
        clean = [s for s in (self._clean(item) for item in stored) if s]
        known = {s["id"] for s in clean}
        # The built-in sounds are always there (a file from an older version, or none).
        clean = [self._clean(d) for d in DEFAULTS if d["id"] not in known] + clean
        with self._lock:
            self._sounds = clean

    def all(self) -> list[dict[str, Any]]:
        with self._lock:
            return [dict(s) for s in self._sounds]

    def get(self, sound_id: str) -> dict[str, Any] | None:
        return next((s for s in self.all() if s["id"] == sound_id), None)

    def labels(self) -> list[str]:
        """Everything an event can be labelled: each sound, then "other"."""
        return [s["id"] for s in self.all()] + [OTHER]

    def normalise_label(self, label: str | None) -> str | None:
        """A label as stored today, or None when it is not one."""
        label = LEGACY_LABELS.get(label, label)
        return label if label in self.labels() else None

    # -- changing --------------------------------------------------------------------
    def _clean(self, item: Any) -> dict[str, Any] | None:
        if not isinstance(item, dict):
            return None
        sound_id = str(item.get("id") or "")
        source = item.get("source")
        if not ID_RE.match(sound_id) or sound_id in RESERVED or source not in SOURCES:
            return None
        classes = [c for c in (item.get("classes") or []) if isinstance(c, str)]
        if self.catalog:
            classes = [c for c in classes if c in self.catalog]
        try:
            threshold = min(0.99, max(0.05, float(item.get("threshold", 0.3))))
        except (TypeError, ValueError):
            threshold = 0.3
        # Cameras for this sound: None = the cameras chosen in the App's options,
        # [] = none at all, a list = exactly these. video: None = as the options say.
        cameras = item.get("cameras")
        if cameras is not None:
            cameras = [c for c in cameras if isinstance(c, str) and CAMERA_RE.match(c)] \
                if isinstance(cameras, list) else None
        video = item.get("video")
        # The name in other languages, for the page: {"he": "...", "ru": "..."}. Optional;
        # a language without one shows the sound's own name.
        names = item.get("names")
        names = {str(lang)[:8]: str(text).strip()[:60] for lang, text in names.items()
                 if isinstance(text, str) and text.strip()} if isinstance(names, dict) else {}
        return {"id": sound_id, "name": str(item.get("name") or sound_id)[:60], "source": source,
                "enabled": bool(item.get("enabled", False)), "classes": classes,
                "threshold": threshold, "cameras": cameras,
                "video": video if isinstance(video, bool) else None, "names": names,
                # bypass: when this sound is heard nothing is announced; the moment is
                # kept as a bypassed event. Never the bark itself.
                "ignore": bool(item.get("ignore", False)) and sound_id != "bark"}

    def _save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self._sounds, indent=1))
        tmp.replace(self.path)

    def add(self, name: str, classes: list[str] | None = None) -> tuple[dict | None, str]:
        """A new sound: from the catalog when classes are given, else one of your own.

        Returns (the sound, "") or (None, why not).
        """
        sound_id = slug(name)
        if not ID_RE.match(sound_id) or sound_id in RESERVED:
            return None, "the name needs at least two letters or digits"
        classes = [c for c in (classes or []) if c in self.catalog]
        sound = self._clean({"id": sound_id, "name": name.strip(), "enabled": bool(classes),
                             "source": "general" if classes else "trained", "classes": classes})
        with self._lock:
            if any(s["id"] == sound_id for s in self._sounds):
                return None, "a sound with this name already exists"
            self._sounds.append(sound)
            self._save()
        return dict(sound), ""

    def update(self, sound_id: str, changes: dict[str, Any]) -> tuple[dict | None, str]:
        """Change name, names, enabled, threshold or the cameras (the id and the source stay)."""
        with self._lock:
            current = next((s for s in self._sounds if s["id"] == sound_id), None)
            if current is None:
                return None, "no such sound"
            merged = dict(current)
            for key in ("name", "enabled", "threshold", "cameras", "video", "names", "ignore"):
                if key in changes:
                    merged[key] = changes[key]
            clean = self._clean(merged)
            if clean is None:
                return None, "not a valid change"
            self._sounds[self._sounds.index(current)] = clean
            self._save()
        return dict(clean), ""

    def remove(self, sound_id: str) -> tuple[bool, str]:
        if any(d["id"] == sound_id for d in DEFAULTS):
            return False, "a built-in sound cannot be removed (it can be switched off)"
        with self._lock:
            before = len(self._sounds)
            self._sounds = [s for s in self._sounds if s["id"] != sound_id]
            if len(self._sounds) == before:
                return False, "no such sound"
            self._save()
        return True, ""
