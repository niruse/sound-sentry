"""Learning a sound of your own from the clips you labelled.

The general model (YAMNet) turns a second of sound into 1024 numbers that
describe it. A sound of your own is a small "head" on top of those numbers: a
logistic regression that says how much a second sounds like the clips you gave
that sound's label, and unlike the clips you gave any other label. Because the
general model has already done the hearing, a few dozen clips are enough and the
learning takes seconds.

A head is used only after it passed its own check: it is trained several times
with some clips held back, and has to be right about the held-back ones.

Pure numpy: no audio files, no model, no Home Assistant. The tests load it alone.
"""
from __future__ import annotations

import json
import threading
import time
from pathlib import Path
from typing import Any, Callable

import numpy as np

MIN_EACH = 8             # clips of the sound, and clips of other things, before learning
GOOD_ENOUGH = 0.75       # share of held-back clips it must get right (averaged over both kinds)
PER_CLIP = 3             # the loudest seconds of a clip that are learned from
BEFORE, AFTER = 3.0, 1.0  # the part of a clip looked at: around the moment the event noted
WAIT = 20.0              # after a new label: wait this long for more before learning
# Learning from corrections: an event of a sound that was labelled as something else.
SURE = 0.8               # a second is dropped only when this sure it is not the sound
MAX_LOST = 0.05          # of the held-back real seconds, at most this share may be dropped
MIN_CAUGHT = 0.3         # and at least this share of the wrong ones must be caught


def region(length: float, at: float | None) -> tuple[float, float]:
    """The seconds of a clip to learn from: around the noted moment, or all of it."""
    if at is None or not 0 <= at <= length + 1:
        return 0.0, length
    start, end = max(0.0, at - BEFORE), min(length, at + AFTER)
    return (start, end) if end - start >= 1.0 else (max(0.0, length - BEFORE - AFTER), length)


def loudest(pieces: list[np.ndarray], keep: int = PER_CLIP) -> list[int]:
    """Indexes of the `keep` loudest pieces (by energy), in their order in the clip."""
    energy = [float(np.mean(np.square(p))) if p.size else 0.0 for p in pieces]
    best = sorted(range(len(pieces)), key=lambda i: -energy[i])[:keep]
    return sorted(i for i in best if energy[i] > 0)


def _sigmoid(z: np.ndarray) -> np.ndarray:
    return 1.0 / (1.0 + np.exp(-np.clip(z, -30, 30)))


def fit(x: np.ndarray, y: np.ndarray, l2: float = 1.0, steps: int = 400) -> dict[str, np.ndarray]:
    """Logistic regression on standardised features; both kinds weigh the same."""
    x = np.asarray(x, dtype=np.float64)
    y = np.asarray(y, dtype=np.float64)
    mean, std = x.mean(axis=0), x.std(axis=0)
    std = np.where(std < 1e-6, 1.0, std)
    z = (x - mean) / std
    n, d = z.shape
    pos, neg = max(y.sum(), 1.0), max(n - y.sum(), 1.0)
    weight = np.where(y > 0.5, 0.5 / pos, 0.5 / neg)          # sums to 1
    w, b = np.zeros(d), 0.0
    rate = 1.0 / (0.25 * d + l2 / n)                           # safe for standardised features
    for _ in range(steps):
        err = (_sigmoid(z @ w + b) - y) * weight
        w -= rate * (z.T @ err + (l2 / n) * w)
        b -= rate * float(err.sum()) * d * 0.5                 # the bias moves at its own pace
    return {"w": w, "b": np.array(b), "mean": mean, "std": std}


def score(head: dict[str, np.ndarray], x: np.ndarray) -> np.ndarray:
    """How much each row of x sounds like the head's sound, 0..1."""
    x = np.atleast_2d(np.asarray(x, dtype=np.float64))
    return _sigmoid(((x - head["mean"]) / head["std"]) @ head["w"] + float(head["b"]))


def check(x: np.ndarray, y: np.ndarray, groups: list[str], folds: int = 5) -> float:
    """Cross-validation by clip: the share of held-back CLIPS judged right, averaged
    over the two kinds. A clip is "the sound" when its loudest second is."""
    clips = sorted(set(groups))
    kind = {c: next(float(y[i]) for i, g in enumerate(groups) if g == c) for c in clips}
    order = [c for k in (1.0, 0.0) for c in clips if kind[c] == k]
    right = {1.0: 0, 0.0: 0}
    total = {1.0: 0, 0.0: 0}
    groups_arr = np.array(groups)
    folds = max(2, min(folds, int(min(sum(kind.values()), len(clips) - sum(kind.values())))))
    for fold in range(folds):
        held = set(order[fold::folds])
        test = np.isin(groups_arr, list(held))
        if not test.any() or test.all() or len(set(y[~test])) < 2:
            continue
        head = fit(x[~test], y[~test])
        got = score(head, x[test])
        for clip in held:
            mine = got[groups_arr[test] == clip]
            total[kind[clip]] += 1
            right[kind[clip]] += int((mine.max() >= 0.5) == (kind[clip] == 1.0))
    if not total[1.0] or not total[0.0]:
        return 0.0
    return round(0.5 * (right[1.0] / total[1.0] + right[0.0] / total[0.0]), 2)


def learn(examples: dict[str, tuple[str, np.ndarray]], sound_id: str) -> dict[str, Any]:
    """Train one sound's head from {clip: (label, vectors[n, d])}.

    Returns {"positives", "negatives", "state", "accuracy", "head"}: state is
    "collecting" (not enough clips yet), "weak" (learned, but its check failed) or
    "ready". The head is there in both of the last two.
    """
    pos = [c for c, (label, v) in examples.items() if label == sound_id and len(v)]
    neg = [c for c, (label, v) in examples.items() if label != sound_id and len(v)]
    out: dict[str, Any] = {"positives": len(pos), "negatives": len(neg), "needed": MIN_EACH,
                           "state": "collecting", "accuracy": None, "head": None}
    if len(pos) < MIN_EACH or len(neg) < MIN_EACH:
        return out
    rows, y, groups = [], [], []
    for clip in pos + neg:
        for vector in examples[clip][1]:
            rows.append(vector)
            y.append(1.0 if clip in pos else 0.0)
            groups.append(clip)
    x, y_arr = np.asarray(rows, dtype=np.float64), np.asarray(y)
    out["accuracy"] = check(x, y_arr, groups)
    out["head"] = fit(x, y_arr)
    out["state"] = "ready" if out["accuracy"] >= GOOD_ENOUGH else "weak"
    return out


def held_back(x: np.ndarray, y: np.ndarray, groups: list[str], folds: int = 5) -> np.ndarray:
    """Every row's score from a head that never saw its clip (NaN when it could not be held back)."""
    clips = sorted(set(groups))
    kind = {c: next(float(y[i]) for i, g in enumerate(groups) if g == c) for c in clips}
    order = [c for k in (1.0, 0.0) for c in clips if kind[c] == k]
    groups_arr = np.array(groups)
    out = np.full(len(groups), np.nan)
    folds = max(2, min(folds, int(min(sum(kind.values()), len(clips) - sum(kind.values())))))
    for fold in range(folds):
        test = np.isin(groups_arr, order[fold::folds])
        if not test.any() or test.all() or len(set(y[~test])) < 2:
            continue
        out[test] = score(fit(x[~test], y[~test]), x[test])
    return out


def learn_correction(examples: dict[str, tuple[str, np.ndarray]], kinds: dict[str, str],
                     sound_id: str) -> dict[str, Any]:
    """Learn when an event of a sound is NOT that sound, from the labels people gave.

    right: clips labelled as the sound. wrong: clips of events that the sound started
    (kinds[clip] == sound_id) and that were labelled as anything else. The head says how
    sure a second is one of the wrong ones. It is used ("ready") only when, on clips it
    never saw, it drops at most MAX_LOST of the real seconds and catches at least
    MIN_CAUGHT of the wrong ones - both at SURE. Otherwise "weak": it decides nothing.
    """
    right = [c for c, (label, v) in examples.items() if label == sound_id and len(v)]
    wrong = [c for c, (label, v) in examples.items()
             if label != sound_id and kinds.get(c) == sound_id and len(v)]
    out: dict[str, Any] = {"right": len(right), "wrong": len(wrong), "needed": MIN_EACH,
                           "state": "collecting", "lost": None, "caught": None, "head": None}
    if len(right) < MIN_EACH or len(wrong) < MIN_EACH:
        return out
    rows, y, groups = [], [], []
    for clip in wrong + right:
        for vector in examples[clip][1]:
            rows.append(vector)
            y.append(1.0 if clip in wrong else 0.0)
            groups.append(clip)
    x, y_arr = np.asarray(rows, dtype=np.float64), np.asarray(y)
    got = held_back(x, y_arr, groups)
    seen = ~np.isnan(got)
    real, false = seen & (y_arr < 0.5), seen & (y_arr > 0.5)
    if not real.any() or not false.any():
        return out
    out["lost"] = round(float((got[real] >= SURE).mean()), 2)
    out["caught"] = round(float((got[false] >= SURE).mean()), 2)
    out["head"] = fit(x, y_arr)
    out["state"] = "ready" if out["lost"] <= MAX_LOST and out["caught"] >= MIN_CAUGHT else "weak"
    return out


def save_head(path: Path, head: dict[str, np.ndarray], facts: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp.npz")
    np.savez(tmp, facts=np.array(json.dumps(facts)), **head)
    tmp.replace(path)


def load_head(path: Path) -> tuple[dict[str, np.ndarray], dict[str, Any]] | None:
    try:
        with np.load(path, allow_pickle=False) as data:
            head = {key: np.array(data[key]) for key in ("w", "b", "mean", "std")}
            facts = json.loads(str(data["facts"]))
        if head["w"].ndim != 1 or head["mean"].shape != head["w"].shape or not isinstance(facts, dict):
            return None
        return head, facts
    except (OSError, ValueError, KeyError):
        return None


class Trainer:
    """Keeps the heads: learns them in the background, says how each is doing, scores live sound.

    labelled():  -> {clip: label}                    every labelled clip
    vectors(clip) -> array[n, d] or None             the general model's numbers for a clip
    own_sounds(): -> [sound id]                      the sounds that are learned (not from the catalog)
    """

    def __init__(self, folder: Path, labelled: Callable[[], dict[str, str]],
                 vectors: Callable[[str], np.ndarray | None], own_sounds: Callable[[], list[str]],
                 changed: Callable[[], None] | None = None, log: Callable[[str], None] | None = None,
                 kinds: Callable[[], dict[str, str]] | None = None,
                 corrected: Callable[[], list[str]] | None = None) -> None:
        # kinds():     -> {clip: the sound that started its event}
        # corrected(): -> [sound id]  the announced sounds whose corrections are learned from
        self._kinds, self._corrected = kinds, corrected
        self._doubt_heads: dict[str, dict[str, np.ndarray]] = {}
        self._doubt_facts: dict[str, dict[str, Any]] = {}
        self.folder = folder
        self._labelled, self._vectors, self._own, self._changed = labelled, vectors, own_sounds, changed
        self._log = log or (lambda text: None)
        self._lock = threading.Lock()
        self._heads: dict[str, dict[str, np.ndarray]] = {}
        self._facts: dict[str, dict[str, Any]] = {}
        self._cache: dict[str, np.ndarray] = {}
        self._busy = False
        self._due = 0.0
        self._timer: threading.Timer | None = None
        for sound_id in own_sounds():
            loaded = load_head(folder / f"{sound_id}.npz")
            if loaded:
                self._heads[sound_id], self._facts[sound_id] = loaded
        for sound_id in (corrected() if corrected is not None else []):
            loaded = load_head(folder / f"not_{sound_id}.npz")
            if loaded:
                self._doubt_heads[sound_id], self._doubt_facts[sound_id] = loaded

    # -- learning from corrections -----------------------------------------------------
    def doubting(self) -> set[str]:
        """The announced sounds whose "it is not that" head passed its check."""
        with self._lock:
            return {s for s, facts in self._doubt_facts.items()
                    if facts.get("state") == "ready" and s in self._doubt_heads}

    def doubts(self, vector: np.ndarray) -> dict[str, float]:
        """How sure one second is NOT each such sound, 0..1 (drop it from SURE up)."""
        with self._lock:
            heads = {s: h for s, h in self._doubt_heads.items()
                     if self._doubt_facts.get(s, {}).get("state") == "ready"}
        return {s: float(score(h, vector)[0]) for s, h in heads.items() if h["w"].shape[0] == np.size(vector)}

    def corrections(self) -> dict[str, dict[str, Any]]:
        """For the page: how learning from corrections stands for every announced sound."""
        if self._corrected is None or self._kinds is None:
            return {}
        labelled, kinds = self._labelled(), self._kinds()
        with self._lock:
            out = {}
            for sound_id in self._corrected():
                facts = dict(self._doubt_facts.get(sound_id) or {"state": "collecting", "lost": None, "caught": None})
                facts.update({"right": sum(1 for label in labelled.values() if label == sound_id),
                              "wrong": sum(1 for c, label in labelled.items()
                                           if label != sound_id and kinds.get(c) == sound_id),
                              "needed": MIN_EACH, "sure": SURE})
                out[sound_id] = facts
        return out

    # -- what the listener asks --------------------------------------------------------
    def ready(self) -> set[str]:
        """The sounds whose head passed its check."""
        with self._lock:
            return {s for s, facts in self._facts.items() if facts.get("state") == "ready" and s in self._heads}

    def scores(self, vector: np.ndarray) -> dict[str, float]:
        """How much one second of sound (its 1024 numbers) is like each learned sound."""
        with self._lock:
            heads = {s: h for s, h in self._heads.items() if self._facts.get(s, {}).get("state") == "ready"}
        out = {}
        for sound_id, head in heads.items():
            if head["w"].shape[0] == np.size(vector):
                out[sound_id] = float(score(head, vector)[0])
        return out

    def like(self, clip: str) -> dict[str, float]:
        """How much a clip is like each learned sound: the best of its seconds, 0..1."""
        with self._lock:
            got = self._cache.get(clip)
        if got is None:
            try:
                got = self._vectors(clip)
            except Exception:  # noqa: BLE001 - a suggestion is optional
                got = None
        if got is None or not len(got):
            return {}
        out: dict[str, float] = {}
        for vector in got:
            for sound_id, value in self.scores(vector).items():
                out[sound_id] = max(out.get(sound_id, 0.0), value)
        return {sound_id: round(value, 2) for sound_id, value in out.items()}

    # -- what the page asks ------------------------------------------------------------
    def status(self) -> dict[str, dict[str, Any]]:
        labels = list(self._labelled().values())
        with self._lock:
            busy = self._busy or self._due > 0
            out = {}
            for sound_id in self._own():
                facts = dict(self._facts.get(sound_id) or {"state": "collecting", "accuracy": None})
                pos = sum(1 for label in labels if label == sound_id)
                facts.update({"positives": pos, "negatives": len(labels) - pos, "needed": MIN_EACH,
                              "learning": busy})
                out[sound_id] = facts
        return out

    def forget(self, sound_id: str) -> None:
        with self._lock:
            self._heads.pop(sound_id, None)
            self._facts.pop(sound_id, None)
        try:
            (self.folder / f"{sound_id}.npz").unlink()
        except OSError:
            pass

    # -- learning ----------------------------------------------------------------------
    def request(self, now: bool = False) -> None:
        """Learn again soon (a label changed), or at once (the button)."""
        with self._lock:
            if self._timer is not None:
                self._timer.cancel()
            self._due = time.time() + (0 if now else WAIT)
            self._timer = threading.Timer(0.05 if now else WAIT, self.learn_all)
            self._timer.daemon = True
            self._timer.start()

    def learn_all(self) -> dict[str, str]:
        """Learn every sound of your own from the labelled clips. One run at a time."""
        with self._lock:
            if self._busy:
                return {}
            self._busy, self._due = True, 0.0
        done: dict[str, str] = {}
        try:
            labelled = self._labelled()
            for gone in [c for c in self._cache if c not in labelled]:
                del self._cache[gone]
            examples: dict[str, tuple[str, np.ndarray]] = {}
            for clip, label in labelled.items():
                if clip not in self._cache:
                    try:
                        got = self._vectors(clip)
                    except Exception as err:  # noqa: BLE001 - one bad clip must not stop the rest
                        self._log(f"clip {clip} could not be read for learning: {err}")
                        got = None
                    if got is None or not len(got):
                        continue
                    self._cache[clip] = np.asarray(got, dtype=np.float32)
                examples[clip] = (label, self._cache[clip])
            for sound_id in self._own():
                result = learn(examples, sound_id)
                head = result.pop("head")
                result["trained_at"] = time.strftime("%Y-%m-%d %H:%M")
                with self._lock:
                    old = self._facts.get(sound_id) or {}
                    kept = (result["state"] != "ready" and old.get("state") == "ready"
                            and sound_id in self._heads)
                    if kept:
                        # a sound that was learned stays learned while it is taught more:
                        # the head that passed its check is used until a new one passes
                        head = self._heads[sound_id]
                        result = dict(old, attempt={"state": result["state"], "accuracy": result["accuracy"],
                                                    "at": result["trained_at"]})
                        self._facts[sound_id] = result
                    elif head is None:
                        self._heads.pop(sound_id, None)
                        self._facts[sound_id] = result
                    else:
                        self._heads[sound_id], self._facts[sound_id] = head, result
                if head is not None:
                    save_head(self.folder / f"{sound_id}.npz", head, result)
                done[sound_id] = result["state"]
                tried = result["attempt"] if kept else result
                self._log(f"sound '{sound_id}': {len([1 for v in labelled.values() if v == sound_id])} clips of it"
                          f" -> {tried['state']}"
                          + (f" (right {tried['accuracy']:.0%} of the time in its check)"
                             if tried["accuracy"] is not None else "")
                          + ("; the one learned before stays in use" if kept else ""))
            self._learn_corrections(examples)
        finally:
            with self._lock:
                self._busy = False
        if self._changed is not None:
            try:
                self._changed()
            except Exception as err:  # noqa: BLE001
                self._log(f"after learning: {err}")
        return done

    def _learn_corrections(self, examples: dict[str, tuple[str, np.ndarray]]) -> None:
        if self._corrected is None or self._kinds is None:
            return
        kinds, wanted = self._kinds(), self._corrected()
        with self._lock:
            gone = [s for s in self._doubt_facts if s not in wanted]
        for sound_id in gone:
            self._drop_doubt(sound_id)
        for sound_id in wanted:
            result = learn_correction(examples, kinds, sound_id)
            head = result.pop("head")
            result["trained_at"] = time.strftime("%Y-%m-%d %H:%M")
            if head is None:
                self._drop_doubt(sound_id)
                continue
            # a head that did not pass decides nothing; it is kept only to say how it stands
            with self._lock:
                self._doubt_heads[sound_id], self._doubt_facts[sound_id] = head, result
            save_head(self.folder / f"not_{sound_id}.npz", head, result)
            self._log(f"corrections of '{sound_id}': {result['right']} real, {result['wrong']} wrong"
                      f" -> {result['state']} (on clips it never saw it would drop {result['lost']:.0%}"
                      f" of the real ones and catch {result['caught']:.0%} of the wrong ones)")

    def _drop_doubt(self, sound_id: str) -> None:
        with self._lock:
            self._doubt_heads.pop(sound_id, None)
            self._doubt_facts.pop(sound_id, None)
        try:
            (self.folder / f"not_{sound_id}.npz").unlink()
        except OSError:
            pass
