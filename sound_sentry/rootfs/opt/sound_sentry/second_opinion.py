"""A second opinion on what a sound was, from a general sound model.

The bark model answers one question about 80 ms of sound: bark or not. It was
trained on a handful of recordings of one dog, and takes other sharp sounds for
a bark. YAMNet (Google, Apache-2.0) was trained on AudioSet and names 521 kinds
of sound -- dog, baby cry, speech, door, music... -- so after the bark model has
confirmed an event, the few seconds around it are given to YAMNet too.

This is an opinion, not a decision: it is written into the event and shown on
the page, and changes nothing about what counts as a bark. It runs once per
event (a few milliseconds each), not on the live sound.

Nothing here imports the bark model or Home Assistant, so the tests load it alone.
"""
from __future__ import annotations

import threading
import time
import zipfile
from pathlib import Path
from typing import Any

import numpy as np

RATE = 16_000
WINDOW = 15_600          # the model's input: 0.975 s at 16 kHz
HOP = 8_000              # a window every half second
# The level the sound is brought to before judging. A quiet recording is "Silence"
# to the model whatever is in it (seen with a microphone 35 dB below the model's
# usual level), so the loudest moment is raised to this.
JUDGE_PEAK = 0.7
# Below this the model has not really heard either sound.
MIN_SCORE = 0.05

DOG = ("Dog", "Bark", "Yip", "Howl", "Bow-wow", "Growling", "Whimper (dog)")
BABY_CRY = ("Baby cry, infant cry", "Crying, sobbing", "Whimper", "Wail, moan")
# Too general to say what the sound was; left out of the "top" names.
VAGUE = ("Silence", "Animal", "Domestic animals, pets", "Inside, small room", "Sound effect")


def verdict(dog: float, cry: float, top: str | None) -> str:
    """One word for the event: "bark", "baby_cry", or the model's own best name."""
    if max(dog, cry) >= MIN_SCORE:
        return "bark" if dog >= cry else "baby_cry"
    return top or "unclear"


def windows(sound: np.ndarray) -> list[np.ndarray]:
    """Half-overlapping model-sized pieces of a 16 kHz mono sound (padded at the end)."""
    sound = np.asarray(sound, dtype=np.float32).reshape(-1)
    if sound.size <= WINDOW:
        return [np.pad(sound, (0, WINDOW - sound.size))]
    starts = range(0, sound.size - WINDOW + HOP, HOP)
    return [np.pad(sound[s:s + WINDOW], (0, max(0, s + WINDOW - sound.size))) for s in starts]


def level_db(sound: np.ndarray) -> float:
    """The loudest moment, in dB below full scale (0 = as loud as can be recorded)."""
    peak = float(np.abs(sound).max()) if np.size(sound) else 0.0
    return round(20 * float(np.log10(max(peak, 1e-6))), 1)


def summarise(scores: np.ndarray, labels: list[str]) -> dict[str, Any]:
    """Class scores (the highest each class reached) -> what gets stored."""
    index = {name: i for i, name in enumerate(labels)}
    dog = max((float(scores[index[n]]) for n in DOG if n in index), default=0.0)
    cry = max((float(scores[index[n]]) for n in BABY_CRY if n in index), default=0.0)
    order = [int(i) for i in np.argsort(scores)[::-1]]
    top = [[labels[i], round(float(scores[i]), 2)] for i in order if labels[i] not in VAGUE][:3]
    return {"model": "yamnet", "dog": round(dog, 2), "baby_cry": round(cry, 2), "top": top,
            "verdict": verdict(dog, cry, top[0][0] if top and top[0][1] >= MIN_SCORE else None)}


class Judge:
    """YAMNet, loaded once. `available` is False when the runtime or the model is missing."""

    def __init__(self, model: Path, threads: int = 1) -> None:
        self.available = False
        self.why = ""
        self._lock = threading.Lock()
        self._interpreter = None
        self.labels: list[str] = []
        self.index: dict[str, int] = {}
        try:
            try:
                from ai_edge_litert.interpreter import Interpreter
            except ImportError:
                from tflite_runtime.interpreter import Interpreter
            # The labels travel inside the model file (a zip appended to it).
            with zipfile.ZipFile(model) as packed:
                self.labels = packed.read(packed.namelist()[0]).decode().splitlines()
            self._interpreter = Interpreter(model_path=str(model), num_threads=threads)
            self._interpreter.allocate_tensors()
            self._input = self._interpreter.get_input_details()[0]
            self._output = self._interpreter.get_output_details()[0]
            self.index = {name: i for i, name in enumerate(self.labels)}
            self.available = True
        except Exception as err:  # noqa: BLE001 - an opinion is optional
            self.why = f"{type(err).__name__}: {err}"

    def classify(self, sound: np.ndarray) -> np.ndarray | None:
        """The highest score each of the 521 classes reaches in the sound.

        sound: mono, 16 kHz, floats in -1..1 at any level - it is brought to one
        level first. None when the model is unavailable. One call at a time: the
        interpreter is not shared between threads (see the lock).
        """
        if not self.available:
            return None
        sound = np.asarray(sound, dtype=np.float32).reshape(-1)
        sound = sound - float(sound.mean()) if sound.size else sound
        peak = float(np.abs(sound).max()) if sound.size else 0.0
        if peak > 0:
            sound = np.clip(sound * (JUDGE_PEAK / peak), -1.0, 1.0)
        best = None
        with self._lock:
            for piece in windows(sound):
                self._interpreter.set_tensor(self._input["index"], piece.reshape(self._input["shape"]))
                self._interpreter.invoke()
                scores = self._interpreter.get_tensor(self._output["index"])[0]
                best = scores.copy() if best is None else np.maximum(best, scores)
        return best

    def judge(self, sound: np.ndarray) -> dict[str, Any] | None:
        """sound: mono, 16 kHz, floats in -1..1 (any level). None when unavailable."""
        if not self.available:
            return None
        sound = np.asarray(sound, dtype=np.float32).reshape(-1)
        heard = level_db(sound - float(sound.mean())) if sound.size else level_db(sound)
        started = time.perf_counter()
        result = summarise(self.classify(sound), self.labels)
        result["ms"] = round((time.perf_counter() - started) * 1000, 1)
        result["level_db"] = heard
        return result
