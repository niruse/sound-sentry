"""Sound Sentry: a Home Assistant App (add-on) that listens to a microphone.

It began as a packaging of Mortaza Doulaty's Woofalytics
(https://github.com/mdoulaty/woofalytics, MIT, see LICENSE): his bark model, his
80 ms feature window (8 x 10 ms blocks -> 16 kHz -> 80 log-mel bins x 6 frames =
480 features), his 0.88 threshold, his "3 of the last 5 windows" confirmation and
his rate limit are still the "original" bark detector here. Around it:

  - any microphone Home Assistant's audio service has; a mono one detects just
    the same and reports no direction. No microphone is not a crash;
  - sounds are a list (sounds.py): the bark, any of a general model's 521 sounds,
    or a sound of your own, each with its own cameras;
  - every event is kept in /media/sound_sentry: its sound clip, a picture (and
    video, with the microphone's sound in it) from each camera, and a small JSON;
  - MQTT discovery: sensors and an event entity in Home Assistant;
  - a page behind ingress to listen, label, add sounds and record examples;
  - a self-test at start runs the bark model on a labelled recording from the
    original repository.

Until version 0.11 the App itself was called Woofalytics: its old Home Assistant
entities are removed and its old event files moved over at start (see legacy()).
"""

from __future__ import annotations

import datetime as dt
import json
import logging
import os
import re
import subprocess
import threading
import time
import urllib.request
import wave
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import numpy as np
import torch
import torchaudio
import torchaudio.transforms as T

from detectors import (BYPASS_AROUND, BYPASS_WAIT, DayCount, NearMiss, Watch, event_types, listening, not_a_dog,
                       same_sound, voices, sound_discovery, worth_asking)
from event_filter import EventFilter
from longrec import LongRecording
from second_opinion import HOP, WINDOW
from training import PER_CLIP, SURE, Trainer, loudest, region
from microphones import (Claims, Recorder, Requests, Stamps, clean_rows, gone_topics, load_rows,
                         mic_discovery, mic_list, save_rows, short_name)
from second_opinion import Judge, level_db
from sounds import OTHER, Sounds

HERE = Path(__file__).resolve().parent
LOG = logging.getLogger("sound_sentry")

FS = 44_100            # capture rate
CHUNK = 441            # 10 ms per read
CHANNELS = 2
BLOCKS_PER_WINDOW = 8  # 80 ms -> 6 fbank frames x 80 bins = 480 features
MODEL_FS = 16_000


def load_options() -> dict:
    opts = {"device": "", "threshold": 0.88, "save_clips": True,
            "clip_seconds_before": 15, "clip_seconds_after": 15, "keep_events": 100, "keep_labelled": 0,
            "cameras": [], "camera_record_seconds": 0, "camera_cooldown_seconds": 30,
            "video_with_sound": True,
            "microphone_volume": 0, "gain_db": 0, "second_opinion": True, "reject_thunder": True,
            "reject_voices": True,
            "unknown_noise_per_day": 20, "languages": ["en"],
            "confirm_hits": 3, "confirm_windows": 5, "barking_seconds": 10,
            "min_seconds_between_events": 1, "max_events_per_minute": 4}
    try:
        opts.update(json.loads(Path("/data/options.json").read_text()))
    except (OSError, ValueError):
        pass
    return opts


def detection_settings(opts: dict) -> dict:
    """The detection logic's numbers, from the options, kept inside sane limits.

    Defaults are the original Woofalytics behaviour: a bark is confirmed when 3 of
    the last 5 windows (80 ms each) are over the threshold, at most one event a
    second and 4 a minute, and "Barking" stays on for 10 s after the last one.
    """
    def num(key, default, low, high, kind=int):
        try:
            return max(low, min(high, kind(opts.get(key, default))))
        except (TypeError, ValueError):
            return default
    windows = num("confirm_windows", 5, 1, 25)
    return {
        "threshold": num("threshold", 0.88, 0.05, 0.99, float),
        "confirm_windows": windows,
        "confirm_hits": min(num("confirm_hits", 3, 1, 25), windows),
        "barking_seconds": num("barking_seconds", 10, 1, 600),
        "min_seconds_between_events": num("min_seconds_between_events", 1, 0, 60),
        "max_events_per_minute": num("max_events_per_minute", 4, 1, 60),
    }


# -- the model, exactly as the original feeds it -----------------------------------------

class Detector:
    def __init__(self) -> None:
        self.model = torch.jit.load(str(HERE / "models" / "traced_model.pt"))
        self.model.eval()
        self.resample = T.Resample(FS, MODEL_FS, dtype=torch.float32)
        try:
            from pyargus.directionEstimation import (
                gen_ula_scanning_vectors, corr_matrix_estimate, DOA_Capon)
            spacing = np.arange(0, 2, 1) * 0.1      # 2 elements, 0.1 lambda (original)
            self._scan = gen_ula_scanning_vectors(spacing, np.arange(0, 181, 1))
            self._corr, self._capon = corr_matrix_estimate, DOA_Capon
        except Exception:  # noqa: BLE001 - direction is a bonus, never a blocker
            LOG.warning("pyargus unavailable: no direction of arrival")
            self._scan = None

    def probability(self, stereo: np.ndarray) -> float | None:
        """stereo: int16, shape (2, n) for one 80 ms window."""
        wav = torch.from_numpy(stereo.astype(np.float32) / 32767.0)
        fb = torchaudio.compliance.kaldi.fbank(
            waveform=self.resample(wav), num_mel_bins=80,
            frame_length=25, frame_shift=10).flatten().unsqueeze(0)
        if fb.size()[1] != 480:
            return None
        with torch.no_grad():
            return float(self.model(fb).item())

    def direction(self, stereo: np.ndarray) -> int | None:
        if self._scan is None or not np.any(stereo[1]):
            return None                      # a mono mic gives no direction
        try:
            corr = self._corr(stereo.T.astype(np.float64), imp="fast")
            return int(np.argmax(self._capon(corr, self._scan)))
        except Exception:  # noqa: BLE001 - e.g. a singular matrix on identical channels
            return None


def self_test(det: Detector, threshold: float) -> dict:
    """Run the model over the labelled sample from the original repo.

    labels.tsv lists the bark onsets (seconds) in dev.wav. A bark counts as found
    when a window within 0.3 s of its onset is over the threshold; windows more than
    1 s from every onset that go over it are false alarms.
    """
    try:
        with wave.open(str(HERE / "selftest" / "dev.wav"), "rb") as wf:
            ch, rate, n = wf.getnchannels(), wf.getframerate(), wf.getnframes()
            audio = np.frombuffer(wf.readframes(n), dtype=np.int16)
        audio = audio.reshape((-1, ch)).T if ch > 1 else np.vstack([audio, audio])
        if rate != FS:
            return {"ok": False, "why": f"sample rate {rate}"}
        onsets = [float(line.split()[1]) for line in
                  (HERE / "selftest" / "labels.tsv").read_text().splitlines()
                  if line.startswith("1693562404574310420")]
        win = CHUNK * BLOCKS_PER_WINDOW
        hits_at = []
        for start in range(0, audio.shape[1] - win, win):
            p = det.probability(audio[:2, start:start + win])
            if p is not None and p >= threshold:
                hits_at.append(start / FS)
        found = sum(1 for o in onsets if any(abs(h - o) <= 0.3 for h in hits_at))
        false = sum(1 for h in hits_at if all(abs(h - o) > 1.0 for o in onsets))
        return {"ok": True, "barks": len(onsets), "found": found, "false_alarms": false,
                "seconds": round(audio.shape[1] / FS, 1)}
    except Exception as err:  # noqa: BLE001
        return {"ok": False, "why": str(err)}


# -- MQTT (Home Assistant discovery) --------------------------------------------------------

class Mqtt:
    BASE = "sound_sentry"

    def __init__(self) -> None:
        self.client = None
        self._turns: dict[str, int] = {}
        try:
            import paho.mqtt.client as mqtt
            info = self._service()
            if not info:
                LOG.warning("No MQTT service from the Supervisor: running without Home Assistant entities")
                return
            c = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id="sound_sentry")
            c.username_pw_set(info.get("username"), info.get("password"))
            c.will_set(f"{self.BASE}/status", "offline", retain=True)
            c.on_connect = lambda *a, **k: self._announce()
            c.on_message = self._message
            c.connect_async(info["host"], int(info.get("port", 1883)))
            c.loop_start()
            self.client = c
        except Exception as err:  # noqa: BLE001
            LOG.warning("MQTT not started: %s", err)

    @staticmethod
    def _service() -> dict | None:
        token = os.environ.get("SUPERVISOR_TOKEN")
        if not token:
            return None
        req = urllib.request.Request("http://supervisor/services/mqtt",
                                     headers={"Authorization": f"Bearer {token}"})
        with urllib.request.urlopen(req, timeout=10) as r:
            return json.load(r).get("data")

    def _message(self, client, userdata, msg) -> None:
        """Home Assistant's long-recording switch."""
        if msg.topic != f"{self.BASE}/long_recording/set" or LONGREC is None:
            return
        want = msg.payload.decode(errors="replace").strip().upper()
        threading.Thread(target=long_switch, args=(want == "ON",), daemon=True).start()

    def long_state(self) -> None:
        if LONGREC is None:
            return
        st = LONGREC.status()
        self.publish("long_recording", "ON" if st["on"] else "OFF")
        self.publish("long_recording/minutes", str(st["minutes"]))
        self.publish("long_recording/attributes", st)

    def _announce(self) -> None:
        dev = {"identifiers": ["sound_sentry"], "name": "Sound Sentry",
               "manufacturer": "Sound Sentry", "model": "Sound detector"}
        avail = {"availability_topic": f"{self.BASE}/status"}
        entities = {
            "binary_sensor/sound_sentry/barking/config": {
                "name": "Barking", "unique_id": "sound_sentry_barking", "device_class": "sound",
                "state_topic": f"{self.BASE}/barking", "payload_on": "ON", "payload_off": "OFF"},
            "sensor/sound_sentry/bark_probability/config": {
                "name": "Bark probability", "unique_id": "sound_sentry_bark_probability",
                "state_topic": f"{self.BASE}/probability", "unit_of_measurement": "%",
                "state_class": "measurement", "icon": "mdi:dog"},
            "sensor/sound_sentry/direction/config": {
                "name": "Bark direction", "unique_id": "sound_sentry_direction",
                "state_topic": f"{self.BASE}/direction", "unit_of_measurement": "°",
                "icon": "mdi:compass"},
            "sensor/sound_sentry/microphone/config": {
                "name": "Microphone", "unique_id": "sound_sentry_microphone",
                "state_topic": f"{self.BASE}/microphone", "entity_category": "diagnostic",
                "icon": "mdi:microphone"},
            "sensor/sound_sentry/self_test/config": {
                "name": "Self-test", "unique_id": "sound_sentry_self_test",
                "state_topic": f"{self.BASE}/self_test", "entity_category": "diagnostic",
                "json_attributes_topic": f"{self.BASE}/self_test/attributes",
                "icon": "mdi:test-tube"},
            "sensor/sound_sentry/level/config": {
                "name": "Input level", "unique_id": "sound_sentry_level",
                "state_topic": f"{self.BASE}/level", "unit_of_measurement": "dB",
                "state_class": "measurement", "icon": "mdi:microphone-settings"},
            "sensor/sound_sentry/second_opinion/config": {
                "name": "Second opinion", "unique_id": "sound_sentry_second_opinion",
                "state_topic": f"{self.BASE}/second_opinion",
                "json_attributes_topic": f"{self.BASE}/second_opinion/attributes",
                "icon": "mdi:scale-balance"},
            "event/sound_sentry/bark/config": {
                "name": "Bark", "unique_id": "sound_sentry_bark_event",
                "state_topic": f"{self.BASE}/event",
                "event_types": event_types(SOUNDS.all(), learned_now())},
            "switch/sound_sentry/long_recording/config": {
                "name": "Long recording", "unique_id": "sound_sentry_long_recording",
                "command_topic": f"{self.BASE}/long_recording/set",
                "state_topic": f"{self.BASE}/long_recording",
                "json_attributes_topic": f"{self.BASE}/long_recording/attributes",
                "icon": "mdi:record-rec"},
            "sensor/sound_sentry/long_recording_minutes/config": {
                "name": "Long recording minutes", "unique_id": "sound_sentry_long_recording_minutes",
                "state_topic": f"{self.BASE}/long_recording/minutes", "unit_of_measurement": "min",
                "json_attributes_topic": f"{self.BASE}/long_recording/attributes",
                "icon": "mdi:timer-outline"},
            "image/sound_sentry/last_bark_picture/config": {
                "name": "Last bark picture", "unique_id": "sound_sentry_last_bark_picture",
                "image_topic": f"{self.BASE}/picture", "content_type": "image/jpeg",
                "icon": "mdi:camera"},
        }
        # The entities and states left on the broker under the App's old name.
        for topic in OLD_DISCOVERY:
            self.client.publish(f"homeassistant/{topic}/config", "", retain=True)
        for topic in OLD_STATES:
            self.client.publish(f"woofalytics/{topic}", "", retain=True)
        for topic, cfg in entities.items():
            cfg = {k: v for k, v in {**cfg, **avail, "device": dev}.items() if v is not None}
            self.client.publish(f"homeassistant/{topic}", json.dumps(cfg), retain=True)
        for topic in GONE_MICS:                 # microphones that are no longer listed
            self.client.publish(f"homeassistant/{topic}", "", retain=True)
        for topic, cfg in mic_discovery(MICS, self.BASE).items():
            self.client.publish(f"homeassistant/{topic}", json.dumps(
                {**cfg, **avail, "device": {"identifiers": ["sound_sentry"]}}), retain=True)
        self.client.publish(f"{self.BASE}/status", "online", retain=True)
        self.client.subscribe(f"{self.BASE}/long_recording/set")
        self.long_state()
        self.announce_sounds(with_event=False)
        for row in STATE.mic_rows():
            for key in ("microphone", "level"):
                if row.get(key) is not None and any(m["id"] == row["id"] and m["listed"] for m in MICS):
                    self.client.publish(f"{self.BASE}/mic/{row['id']}/{key}", str(row[key]), retain=True)
        for topic, value in STATE.retained().items():
            self.client.publish(f"{self.BASE}/{topic}", value, retain=True)

    def publish(self, topic: str, value, retain: bool = True) -> None:
        if self.client is not None:
            self.client.publish(f"{self.BASE}/{topic}",
                                value if isinstance(value, str) else json.dumps(value),
                                retain=retain)


    def announce_sounds(self, with_event: bool = True) -> None:
        """A "heard" sensor for every catalog sound that is switched on; the others'
        sensors are removed. Called at start and whenever the list is edited."""
        if self.client is None:
            return
        dev = {"identifiers": ["sound_sentry"]}
        avail = {"availability_topic": f"{self.BASE}/status"}
        sounds, learned = SOUNDS.all(), learned_now()
        for topic, cfg in sound_discovery(sounds, self.BASE, learned).items():
            payload = "" if cfg is None else json.dumps({**cfg, **avail, "device": dev})
            self.client.publish(f"homeassistant/{topic}", payload, retain=True)
            if cfg is not None:
                self.client.publish(cfg["state_topic"], "OFF", retain=True)
        if with_event:                        # the event entity lists every kind it can fire
            self.client.publish("homeassistant/event/sound_sentry/bark/config", json.dumps({
                "name": "Bark", "unique_id": "sound_sentry_bark_event",
                "state_topic": f"{self.BASE}/event", "event_types": event_types(sounds, learned),
                **avail, "device": dev}), retain=True)

    def forget_sound(self, sound_id: str) -> None:
        if self.client is not None:
            self.client.publish(f"homeassistant/binary_sensor/sound_sentry/sound_{sound_id}/config",
                                "", retain=True)

    def pulse(self, sound_id: str, seconds: float) -> None:
        """A sound's sensor goes on now and off `seconds` after the LAST time it was heard."""
        turn = self._turns[sound_id] = self._turns.get(sound_id, 0) + 1
        self.publish(f"sound/{sound_id}", "ON")

        def off() -> None:
            if self._turns.get(sound_id) == turn:
                self.publish(f"sound/{sound_id}", "OFF")
        threading.Timer(seconds, off).start()

    def publish_raw(self, topic: str, payload: bytes) -> None:
        if self.client is not None:
            self.client.publish(f"{self.BASE}/{topic}", payload, retain=True)


class State:
    """The latest values, for the web page and for MQTT re-announces."""

    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.probs: list[float] = []
        self.values = {"barking": "OFF", "microphone": "starting", "self_test": "running"}
        self.mics: dict[str, dict] = {}      # per microphone: name, microphone, level, probs

    def retained(self) -> dict:
        with self.lock:
            return dict(self.values)

    def set(self, key: str, value: str) -> None:
        with self.lock:
            self.values[key] = value

    def mic(self, mic: dict, key: str, value) -> None:
        with self.lock:
            row = self.mics.setdefault(mic["id"], {"name": mic["name"], "probs": []})
            row[key] = value
            if key == "level":                     # one every 2 s: 150 = the last 5 minutes
                try:
                    row["levels"] = (row.get("levels") or [])[-149:] + [float(value)]
                except (TypeError, ValueError):
                    pass

    def add_prob(self, mic: dict, p: float) -> float:
        """Note one window's bark probability; gives the highest of the last 2 seconds."""
        with self.lock:
            row = self.mics.setdefault(mic["id"], {"name": mic["name"], "probs": []})
            row["probs"] = (row["probs"] + [p])[-25:]
            if mic["first"]:
                self.probs = row["probs"]
            return max(row["probs"])

    def mic_rows(self) -> list[dict]:
        with self.lock:
            return [{"id": ident, "name": row.get("name"), "microphone": row.get("microphone"),
                     "level": row.get("level"), "work_ms": row.get("work_ms"),
                     "levels": list(row.get("levels") or []),
                     "bark_probability": max(row["probs"][-16:]) if row.get("probs") else 0}
                    for ident, row in self.mics.items()]


STATE = State()


# -- capture ----------------------------------------------------------------------------------

def parse_sources(pactl_out: str) -> dict[str, int]:
    """`pactl list short sources` -> {microphone name: channels}.

    Columns are tab-separated: index, name, module, sample spec ("s16le 2ch
    44100Hz"), state. Monitors (of outputs) and the null sink are not microphones.
    """
    found: dict[str, int] = {}
    for line in pactl_out.splitlines():
        cols = line.split("	")
        if len(cols) < 2:
            continue
        name = cols[1]
        if name.endswith(".monitor") or "auto_null" in name:
            continue
        channels = 1
        for word in (cols[3].split() if len(cols) > 3 else []):
            if word.endswith("ch") and word[:-2].isdigit():
                channels = int(word[:-2])
        found[name] = channels
    return found


def pick_source(mics: dict[str, int], wanted: str) -> str | None:
    """The microphone named in the `device` option, else the first real one."""
    if wanted:
        for name in mics:
            if wanted.lower() in name.lower():
                return name
    return next(iter(mics), None)


# -- bark events: what was heard and what was seen, kept together ---------------------------

EVENTS = Path("/media/sound_sentry")
# <event>.wav / <event>.json / <event>_<camera>_<HHMMSS>.jpg|mp4 ; <event> = YYYYmmdd-HHMMSS
EVENT_RE = re.compile(r"^(\d{8}-\d{6})(?:_([a-z0-9_]+?)_(\d{6}))?\.(wav|json|jpg|mp4)$")


def event_stamp(when: dt.datetime | None = None) -> str:
    return f"{when or dt.datetime.now():%Y%m%d-%H%M%S}"


def next_stamp(stamp: str) -> str:
    """The event name one second later (two microphones never share a name)."""
    return event_stamp(dt.datetime.strptime(stamp, "%Y%m%d-%H%M%S") + dt.timedelta(seconds=1))


def note_event(folder: Path, event: str, probability: float, direction: int | None,
               audio_bark_at: float | None = None, kind: str = "bark",
               microphone: str | None = None, bypassed: str | None | bool = False) -> dict:
    """Create or update <event>.json: the strongest probability, the bark count.

    bypassed: the id of the bypassed sound that this event is (it is then kept apart
    from the other events); None when something that is announced was heard in it
    after all; False leaves it as it is.

    kind is what started the event: a sound's id ("bark"), "manual" for the Record
    button, "unknown" for a loud sound nothing recognised, or "near" for a bark the
    model almost confirmed. It is set once.
    """
    path = folder / f"{event}.json"
    try:
        meta = json.loads(path.read_text())
    except (OSError, ValueError):
        meta = {"barks": 0, "probability": 0.0, "direction": None, "kind": kind,
                "audio_bark_at": audio_bark_at, "bark_epoch": round(time.time(), 2)}
        if microphone:
            meta["microphone"] = microphone
    meta["barks"] = int(meta.get("barks", 0)) + 1
    if bypassed:
        meta["bypassed"] = str(bypassed)
    elif bypassed is None and meta.pop("bypassed", None):
        # something announced was heard in a bypassed event: it is that sound's event now
        meta.update(kind=kind, probability=0.0, barks=1)
        if audio_bark_at is not None:
            meta["audio_bark_at"] = audio_bark_at
    if probability >= float(meta.get("probability") or 0):
        meta["probability"] = round(float(probability), 2)
        meta["direction"] = direction
    try:
        folder.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(meta))
    except OSError as err:
        LOG.warning("Cannot write %s: %s", path, err)
    return meta


def list_events(folder: Path) -> list[dict]:
    """The events in the folder, newest first, each with its sound, pictures and videos."""
    events: dict[str, dict] = {}
    try:
        files = sorted(f.name for f in folder.iterdir())
    except OSError:
        return []
    for name in files:
        m = EVENT_RE.match(name)
        if not m:
            continue
        ev = events.setdefault(m[1], {"id": m[1], "audio": None, "pictures": [], "videos": [],
                                      "barks": None, "probability": None, "direction": None,
                                      "audio_bark_at": None, "sound_in_video": None,
                                      "label": None, "second_opinion": None, "kind": "bark",
                                      "microphone": None, "bypassed": None})
        kind = m[4]
        if kind == "wav" and not m[2]:
            ev["audio"] = name
        elif kind == "json" and not m[2]:
            try:
                meta = json.loads((folder / name).read_text())
                for key in ("barks", "probability", "direction", "audio_bark_at", "sound_in_video",
                            "second_opinion", "microphone", "bypassed"):
                    ev[key] = meta.get(key)
                ev["kind"] = meta.get("kind") or "bark"
                ev["label"] = SOUNDS.normalise_label(meta.get("label"))
            except (OSError, ValueError):
                pass
        elif m[2] and kind in ("jpg", "mp4"):
            ev["pictures" if kind == "jpg" else "videos"].append(
                {"camera": m[2], "at": m[3], "file": name})
    return sorted(events.values(), key=lambda e: e["id"], reverse=True)


# -- the App's former name -----------------------------------------------------------------
OLD_EVENTS = Path("/media/woofalytics")
OLD_DISCOVERY = [
    "binary_sensor/woofalytics/barking", "sensor/woofalytics/bark_probability",
    "sensor/woofalytics/direction", "sensor/woofalytics/microphone", "sensor/woofalytics/self_test",
    "sensor/woofalytics/level", "sensor/woofalytics/second_opinion", "event/woofalytics/bark",
    "image/woofalytics/last_bark_picture",
]
OLD_STATES = ["status", "barking", "probability", "direction", "microphone", "self_test",
              "self_test/attributes", "level", "second_opinion", "second_opinion/attributes", "picture"]


def move_old_events(old: Path, new: Path) -> int:
    """Bring the event files kept under the App's old name into today's folder.

    Nothing is overwritten, and the old folder goes when it is empty.
    """
    try:
        names = [f.name for f in old.iterdir()]
    except OSError:
        return 0
    moved = 0
    new.mkdir(parents=True, exist_ok=True)
    for name in names:
        if EVENT_RE.match(name) and not (new / name).exists():
            try:
                (old / name).replace(new / name)
                moved += 1
            except OSError as err:
                LOG.warning("Could not move %s: %s", name, err)
    try:
        old.rmdir()
    except OSError:
        pass
    return moved


# The sounds the App knows; every one is also a label an event can be given (plus
# "other"). Replaced in main() by the list kept in /data; the tests point it at a
# temporary file.
SOUNDS = Sounds(Path("/data/sounds.json"))
# Set by the page's "Record now" button; the listener saves a clip when it sees it.
RECORD = Requests()          # the Record button, per microphone
MICS: list[dict] = []        # the microphones listened to (set in main)
GONE_MICS: list[str] = []    # discovery topics of microphones no longer listed
MIC_ROWS = Path("/data/microphone_rows.json")    # the microphones chosen on the page
UNEXPLAINED: DayCount | None = None    # today's "loud sound" and "almost a bark" clips; set in capture_loop
UNEXPLAINED_FILE = Path("/data/unexplained_today.json")
MIC_GENERAL = {"volume": 0, "gain_db": 0}        # the options' volume and gain, for the page
RESTART = None               # restarts the App after the choice changed (set in main)
LONGREC: LongRecording | None = None    # the long recording, Start to Stop (set in main)


def long_switch(on: bool) -> dict:
    """Start or stop the long recording on every microphone listened to."""
    if LONGREC is None:
        return {"on": False, "why": "not ready"}
    if on:
        return LONGREC.start([(m["id"], re.sub(r"[^\w-]+", "-", m["name"] or "").strip("-"))
                              for m in MICS] or [("main", "")])
    return LONGREC.stop()


def restart_self() -> None:
    """Ask the Supervisor to restart this App: a new choice of microphones is read at start."""
    token = os.environ.get("SUPERVISOR_TOKEN")
    if not token:
        return
    try:
        req = urllib.request.Request("http://supervisor/addons/self/restart", data=b"", method="POST",
                                     headers={"Authorization": f"Bearer {token}"})
        urllib.request.urlopen(req, timeout=60).read()
    except Exception as err:  # noqa: BLE001
        LOG.warning("Could not restart the App by itself (%s): restart it to use the new microphones", err)
CLAIMS = Claims()            # which source each listed microphone has
STAMPS = Stamps()            # event names two microphones never share
LAST_BARK = [0.0]            # when the last bark was, whichever microphone heard it
TRAINER: Trainer | None = None   # the learned sounds' heads (set in main)


def catalog_names(folder: Path, catalog: list[str]) -> dict[str, list[str]]:
    """The catalog's names in other languages: {language: names, in the catalog's order}.

    A file that does not have exactly one name for every catalog sound is left out,
    so a name can never land on the wrong sound.
    """
    out: dict[str, list[str]] = {}
    for path in sorted(folder.glob("names_*.txt")):
        try:
            names = [line.strip() for line in path.read_text(encoding="utf-8").splitlines()]
        except OSError:
            continue
        if catalog and len(names) == len(catalog) and all(names):
            out[path.stem[len("names_"):]] = names
    return out


NAMES: dict[str, list[str]] = {}     # set in main
KNOWN_LANGUAGES = ("en", "he", "ru")
LANGUAGES: list[str] = ["en"]        # the page's languages, from the options (set in main)


def page_languages(opts: dict) -> list[str]:
    """The languages the page offers, from the `languages` option: the known ones, in
    the order given, each once. English alone when none is given."""
    chosen: list[str] = []
    for lang in opts.get("languages") or []:
        lang = str(lang).strip().lower()
        if lang in KNOWN_LANGUAGES and lang not in chosen:
            chosen.append(lang)
    return chosen or ["en"]


def learned_now() -> set[str]:
    """The sounds of your own that have been learned well enough to listen for."""
    return TRAINER.ready() if TRAINER is not None else set()


def labelled_clips(folder: Path) -> dict[str, str]:
    """{event: label} for every labelled event that still has its sound clip."""
    return {ev["id"]: ev["label"] for ev in list_events(folder) if ev.get("label") and ev.get("audio")}


def event_kinds(folder: Path) -> dict[str, str]:
    """{event: the sound that started it} for every event."""
    return {ev["id"]: ev["kind"] for ev in list_events(folder)}


def corrected_sounds() -> list[str]:
    """The sounds that are announced: their events' corrections are learned from."""
    return [s["id"] for s in SOUNDS.all() if s.get("enabled") and not s.get("ignore")]


def doubted(mark: object) -> str | None:
    """The sound an event was judged NOT to be, from its "bypassed" mark; else None."""
    return mark[4:] if isinstance(mark, str) and mark.startswith("not:") else None


def clip_pieces(sound: np.ndarray, at: float | None, rate: int = MODEL_FS) -> list[np.ndarray]:
    """The seconds of a clip a sound is learned from: model-sized windows, half a second
    apart, around the moment the event noted - the loudest few of them.

    sound: mono, at `rate`. A window that would run past the end is left out.
    """
    start, end = region(len(sound) / rate, at)
    part = sound[int(start * rate):int(end * rate)]
    pieces = [part[i:i + WINDOW] for i in range(0, max(len(part) - WINDOW, 0) + 1, HOP)]
    pieces = [p for p in pieces if len(p) == WINDOW]
    return [pieces[i] for i in loudest(pieces, PER_CLIP)]


def clip_vectors(folder: Path, event: str, judge, resample) -> np.ndarray | None:
    """The general model's describing numbers for one event's clip (a row per piece)."""
    try:
        with wave.open(str(folder / f"{event}.wav"), "rb") as wf:
            channels, rate = wf.getnchannels(), wf.getframerate()
            raw = np.frombuffer(wf.readframes(wf.getnframes()), dtype=np.int16)
        meta = json.loads((folder / f"{event}.json").read_text())
    except (OSError, ValueError, wave.Error, EOFError):
        return None
    if rate != FS or not raw.size:
        return None
    mono = raw.reshape((-1, channels)).astype(np.float32).mean(axis=1) / 32768.0
    at = meta.get("audio_bark_at") if isinstance(meta, dict) else None
    rows = []
    for piece in clip_pieces(np.asarray(resample(mono), dtype=np.float32), at):
        looked = judge.look(piece)
        if looked is not None and len(looked[1]):
            rows.append(looked[1][0])
    return np.asarray(rows, dtype=np.float32) if rows else None


def read_label(folder: Path, event: str) -> str | None:
    try:
        label = json.loads((folder / f"{event}.json").read_text()).get("label")
    except (OSError, ValueError, AttributeError):
        return None
    return SOUNDS.normalise_label(label)


def set_label(folder: Path, event: str, label: str | None) -> dict | None:
    """Say what an event really was: a sound's id, "other", or None to take the label off.

    The label is kept in the event's JSON, next to its sound clip: labelled clips are
    what the model can be retrained on. None when there is no such event.
    """
    if label is not None:
        label = SOUNDS.normalise_label(label)
        if label is None:
            return None
    if not re.fullmatch(r"\d{8}-\d{6}", event or ""):
        return None
    path = folder / f"{event}.json"
    try:
        known = path.is_file() or (folder / f"{event}.wav").is_file()
    except OSError:
        known = False
    if not known:
        return None
    try:
        meta = json.loads(path.read_text())
        if not isinstance(meta, dict):
            meta = {}
    except (OSError, ValueError):
        meta = {}
    if label is None:
        meta.pop("label", None)
        meta.pop("labelled_at", None)
    else:
        meta["label"] = label
        meta["labelled_at"] = round(time.time())
        if doubted(meta.get("bypassed")) == label:
            # the App judged it was not that sound, and is told it was: an event like the others again
            meta.pop("bypassed", None)
    try:
        path.write_text(json.dumps(meta))
    except OSError as err:
        LOG.warning("Cannot write %s: %s", path, err)
        return None
    return meta


LEAST_LABELLED = 10      # of each label: what learning a sound needs, and a little more


def prune_events(folder: Path, keep: int, keep_labelled: int = 0) -> int:
    """Keep the newest `keep` events with all their files (0 = keep everything).

    A labelled event older than that loses its pictures and videos but keeps its
    sound clip and its JSON, because a clip someone labelled is training data: of
    each label the newest `keep_labelled` such clips (0 = all of them; never fewer
    than LEAST_LABELLED). Returns how many events were removed whole.
    """
    if keep <= 0:
        return 0
    try:
        names = [f.name for f in folder.iterdir()]
    except OSError:
        return 0
    ids = sorted({m[1] for m in map(EVENT_RE.match, names) if m}, reverse=True)
    old = set(ids[keep:])
    labelled, seen = set(), {}
    for event in ids[keep:]:                         # newest first
        label = read_label(folder, event)
        if not label:
            continue
        seen[label] = seen.get(label, 0) + 1
        if keep_labelled <= 0 or seen[label] <= max(keep_labelled, LEAST_LABELLED):
            labelled.add(event)
    for name in names:
        m = EVENT_RE.match(name)
        if not m or m[1] not in old:
            continue
        if m[1] in labelled and not m[2]:        # the clip and the JSON of a labelled event
            continue
        try:
            (folder / name).unlink()
        except OSError:
            pass
    return len(old - labelled)


# -- the microphone's sound inside the cameras' videos --------------------------------------

def ffmpeg_exe() -> str | None:
    try:
        import imageio_ffmpeg
        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception:  # noqa: BLE001
        import shutil
        return shutil.which("ffmpeg")


def parse_duration(text: str) -> float | None:
    """Seconds from ffmpeg's "Duration: 00:00:20.03" line."""
    m = re.search(r"Duration:\s*(\d+):(\d+):(\d+(?:\.\d+)?)", text or "")
    return int(m[1]) * 3600 + int(m[2]) * 60 + float(m[3]) if m else None


def sound_offset(bark_epoch: float, audio_bark_at: float,
                 video_end_epoch: float, video_seconds: float) -> float:
    """Where in the sound clip the video starts, in seconds.

    The clip starts audio_bark_at seconds before the bark. A camera recording
    starts a little after the bark (the stream has to come up), which nobody
    reports - but its file is finished when the recording ends, so its start is
    its end minus its length.
    """
    return (video_end_epoch - video_seconds) - (bark_epoch - audio_bark_at)


def video_seconds(exe: str, video: Path) -> float | None:
    out = subprocess.run([exe, "-hide_banner", "-i", str(video)],
                         capture_output=True, text=True, timeout=60)
    return parse_duration(out.stderr)


def add_sound(exe: str, video: Path, audio: Path, offset: float) -> bool:
    """Replace the video's sound with the microphone's, from `offset` in the clip.

    The picture is copied as it is (no re-encoding), so this takes a second.
    """
    tmp = video.with_name(video.stem + ".tmp.mp4")       # not an event file name
    cmd = [exe, "-y", "-loglevel", "error", "-i", str(video),
           "-ss", f"{max(0.0, offset):.2f}", "-i", str(audio),
           "-map", "0:v:0", "-map", "1:a:0", "-c:v", "copy", "-c:a", "aac", "-b:a", "128k",
           "-movflags", "+faststart", str(tmp)]
    try:
        run = subprocess.run(cmd, capture_output=True, text=True, timeout=300)
        if run.returncode != 0 or not tmp.is_file() or tmp.stat().st_size == 0:
            LOG.warning("Could not add the sound to %s: %s", video.name, run.stderr.strip()[-300:])
            return False
        os.replace(tmp, video)
        return True
    except Exception as err:  # noqa: BLE001
        LOG.warning("Could not add the sound to %s: %s", video.name, err)
        return False
    finally:
        try:
            tmp.unlink()
        except OSError:
            pass


def wait_for_file(path: Path, seconds: float, step: float = 2.0) -> bool:
    """True once the file exists and has stopped growing."""
    deadline, size = time.time() + seconds, -1
    while time.time() < deadline:
        try:
            now = path.stat().st_size
        except OSError:
            now = -1
        if now > 0 and now == size:
            return True
        size = now
        time.sleep(step)
    return False


# -- cameras (Home Assistant camera entities, through the Supervisor's API proxy) --------

class Cameras:
    """A picture (and optionally a recording) from each chosen camera, per bark.

    The picture is fetched by this App and written to /media/sound_sentry, so it
    needs no Home Assistant path configuration; the first one is also published
    as the "Last bark picture" entity. A recording is made by Home Assistant's
    own camera.record into the same folder (its media folder is allowed by default).
    Files carry the bark event's name, so they sit next to its sound clip.
    """
    API = "http://supervisor/core/api"
    FOLDER = EVENTS

    def __init__(self, opts: dict, mqtt) -> None:
        self.mqtt = mqtt
        self.cams = []
        for cam in opts.get("cameras") or []:
            cam = str(cam).strip().lower()
            if re.fullmatch(r"camera\.[a-z0-9_]+", cam):
                if cam not in self.cams:
                    self.cams.append(cam)
            elif cam:
                LOG.warning("cameras: '%s' is not a camera entity id (camera.something) - skipped", cam)
        self.record = max(0, int(opts.get("camera_record_seconds") or 0))
        self.cooldown = max(0, int(opts.get("camera_cooldown_seconds") or 0))
        self.keep = int(opts.get("keep_events", 100))
        self.sound = bool(opts.get("video_with_sound", True))
        self.token = os.environ.get("SUPERVISOR_TOKEN")
        self.last = 0.0
        self.last_event = ""
        self._listed: list[dict[str, str]] = []
        self._listed_at = 0.0
        if self.cams:
            LOG.info("Cameras at each bark: %s%s", self.cams,
                     f", recording {self.record} s" if self.record else "")
            if not self.token:
                LOG.warning("No Supervisor token: cameras cannot be reached")

    def _call(self, path: str, body: dict | None = None, timeout: float = 20) -> bytes:
        req = urllib.request.Request(
            f"{self.API}/{path}",
            data=json.dumps(body).encode() if body is not None else None,
            headers={"Authorization": f"Bearer {self.token}", "Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.read()

    # A video for a sound that asks for one while the options set no length.
    DEFAULT_RECORD = 20

    def plan(self, sound: dict | None, mic: dict | None = None) -> tuple[list[str], int]:
        """The cameras and the video length (0 = pictures only) for one sound.

        A sound may name its own cameras ([] = none) and say whether it wants a
        video; what it leaves open comes from the microphone that heard it, when
        that one has cameras of its own, and then from the App's options.
        """
        sound = sound or {}
        near = [c for c in (mic or {}).get("cameras") or [] if re.fullmatch(r"camera\.[a-z0-9_]+", c)]
        if sound.get("cameras") is not None:
            cams = list(sound["cameras"])
        else:
            cams = near or self.cams
        video = sound.get("video")
        if video is None:
            return cams, self.record
        return cams, ((self.record or self.DEFAULT_RECORD) if video else 0)

    def available(self) -> list[dict[str, str]]:
        """Home Assistant's cameras, for the page to choose from (kept for a minute)."""
        if time.time() - self._listed_at < 60:
            return self._listed
        found: list[dict[str, str]] = []
        try:
            for state in json.loads(self._call("states")):
                entity = str(state.get("entity_id") or "")
                if entity.startswith("camera."):
                    name = (state.get("attributes") or {}).get("friendly_name") or entity
                    found.append({"id": entity, "name": str(name)})
        except Exception as err:  # noqa: BLE001 - the page then shows the ones in use
            LOG.warning("Could not list Home Assistant's cameras: %s", err)
            found = [{"id": c, "name": c} for c in self.cams]
        self._listed, self._listed_at = sorted(found, key=lambda c: c["name"].lower()), time.time()
        return self._listed

    def on_bark(self, event: str, now: float | None = None, cams: list[str] | None = None,
                record: int | None = None) -> bool:
        """Start a capture for this event.

        The first bark of an event is always captured, so every event has its
        pictures; the cooldown only limits further captures inside one event.
        cams / record: this sound's own choice (see plan); None = the options'.
        """
        now = time.time() if now is None else now
        cams = self.cams if cams is None else cams
        record = self.record if record is None else record
        if not cams or not self.token:
            return False
        if event == self.last_event and now - self.last < self.cooldown:
            return False
        self.last, self.last_event = now, event
        stamp = f"{event}_{{cam}}_{dt.datetime.now():%H%M%S}"
        threading.Thread(target=self.capture, args=(stamp, cams, record), daemon=True).start()
        return True

    def capture(self, stamp: str, cams: list[str] | None = None, record: int | None = None) -> None:
        """stamp: "<event>_{cam}_<HHMMSS>", the file name without its extension."""
        cams = self.cams if cams is None else cams
        record = self.record if record is None else record
        try:
            self.FOLDER.mkdir(parents=True, exist_ok=True)
        except OSError as err:
            LOG.warning("Cannot use %s: %s", self.FOLDER, err)
            return
        published = False
        for cam in cams:
            name = cam.split(".", 1)[1]
            if record:                               # start first: it runs for a while
                threading.Thread(target=self._record, args=(cam, stamp.format(cam=name), record),
                                 daemon=True).start()
            try:
                jpg = self._call(f"camera_proxy/{cam}")
                (self.FOLDER / f"{stamp.format(cam=name)}.jpg").write_bytes(jpg)
                LOG.info("Picture from %s (%d KB)", cam, len(jpg) // 1024)
                if not published:
                    self.mqtt.publish_raw("picture", jpg)
                    published = True
            except Exception as err:  # noqa: BLE001 - one dead camera must not stop the rest
                LOG.warning("No picture from %s: %s", cam, err)
        prune_events(self.FOLDER, self.keep)

    def _record(self, cam: str, base: str, seconds: int | None = None) -> None:
        seconds = seconds or self.record or self.DEFAULT_RECORD
        try:
            self._call("services/camera/record",
                       {"entity_id": cam, "duration": seconds,
                        "filename": f"/media/sound_sentry/{base}.mp4"},
                       timeout=seconds + 60)
        except Exception as err:  # noqa: BLE001
            LOG.warning("No recording from %s: %s", cam, err)
            return
        video = self.FOLDER / f"{base}.mp4"
        # Home Assistant writes the file when the recording ends.
        if not wait_for_file(video, seconds + 90):
            LOG.warning("No video file from %s (does this camera stream?)", cam)
            return
        LOG.info("Recorded %s", video.name)
        if self.sound:
            self._add_sound(video, base[:15])

    def _add_sound(self, video: Path, event: str) -> None:
        """Put the event's microphone clip into the video, lined up in time."""
        exe = ffmpeg_exe()
        audio = self.FOLDER / f"{event}.wav"
        if not exe:
            LOG.warning("ffmpeg is missing: %s keeps its own sound", video.name)
            return
        ended = video.stat().st_mtime
        if not wait_for_file(audio, 120):
            LOG.info("No sound clip for %s (save_clips off?): the video keeps its own sound", event)
            return
        try:
            meta = json.loads((self.FOLDER / f"{event}.json").read_text())
            length = video_seconds(exe, video)
            offset = sound_offset(float(meta["bark_epoch"]), float(meta["audio_bark_at"]),
                                  ended, float(length))
        except Exception as err:  # noqa: BLE001
            LOG.warning("Cannot line up %s with its sound: %s", video.name, err)
            return
        if add_sound(exe, video, audio, offset):
            LOG.info("Sound added to %s (video starts %.1f s into the clip)", video.name, offset)
            try:
                path = self.FOLDER / f"{event}.json"
                meta = json.loads(path.read_text())
                meta["sound_in_video"] = True
                path.write_text(json.dumps(meta))
            except (OSError, ValueError):
                pass


# -- how loud the microphone is ---------------------------------------------------------

def parse_volume(pactl_out: str, source: str) -> str | None:
    """The volume of one source in `pactl list sources`, e.g. "100%" ("muted" when it is)."""
    block = None
    for chunk in pactl_out.split("Source #"):
        if any(line.strip() == f"Name: {source}" for line in chunk.splitlines()):
            block = chunk
            break
    if block is None:
        return None
    volume = muted = None
    for line in block.splitlines():
        line = line.strip()
        if line.startswith("Mute:"):
            muted = line.split(":", 1)[1].strip() == "yes"
        elif line.startswith("Volume:") and volume is None:
            found = re.search(r"(\d+)%", line)
            volume = f"{found[1]}%" if found else None
    return "muted" if muted else volume


def source_volume(source: str) -> str | None:
    try:
        out = subprocess.run(["pactl", "list", "sources"], capture_output=True, text=True,
                             timeout=10).stdout
    except Exception:  # noqa: BLE001
        return None
    return parse_volume(out, source)


def set_source_volume(source: str, percent: int) -> None:
    for command in (["pactl", "set-source-mute", source, "0"],
                    ["pactl", "set-source-volume", source, f"{percent}%"]):
        try:
            subprocess.run(command, capture_output=True, timeout=10)
        except Exception as err:  # noqa: BLE001
            LOG.warning("Could not run %s: %s", " ".join(command), err)


def suggested_gain(loudest_db: float) -> int:
    """Software gain that would bring the loudest moment heard to about -6 dB."""
    return max(0, min(40, int(round(-6 - loudest_db))))


def real_sources() -> dict[str, int]:
    """Microphones the Supervisor's audio service really has, with their channels.

    Through PulseAudio the App can always "open" the default input -- with no
    microphone that is a dummy source that records silence, and the first build
    said "Listening on pulse" with nothing plugged in.
    """
    import subprocess
    try:
        out = subprocess.run(["pactl", "list", "short", "sources"], capture_output=True,
                             text=True, timeout=10).stdout
    except Exception:  # noqa: BLE001
        return {}
    return parse_sources(out)


MIC_SOURCES = real_sources       # what the page's list of microphones is made from


def find_device(pa, wanted: str) -> tuple[int | None, str]:
    inputs = []
    for i in range(pa.get_device_count()):
        info = pa.get_device_info_by_index(i)
        if info.get("maxInputChannels", 0) > 0:
            inputs.append((i, info.get("name", "?"), int(info["maxInputChannels"])))
    LOG.info("Input devices: %s", [f"{i}:{n} ({c} ch)" for i, n, c in inputs])
    for i, name, _c in inputs:
        if wanted and wanted.lower() in name.lower():
            return i, name
    for i, name, _c in inputs:
        if name in ("default", "pulse"):
            return i, name                      # Home Assistant's audio service
    return (inputs[0][0], inputs[0][1]) if inputs else (None, "")


def quiet_alsa() -> None:
    """Stop ALSA's library from printing dozens of harmless lines per device scan.

    PortAudio probes every ALSA device name; through Home Assistant's audio service
    most do not exist, and each miss is printed to the log. The handler must stay
    referenced for the life of the process.
    """
    try:
        import ctypes
        handler_type = ctypes.CFUNCTYPE(None, ctypes.c_char_p, ctypes.c_int, ctypes.c_char_p,
                                        ctypes.c_int, ctypes.c_char_p)
        quiet_alsa.handler = handler_type(lambda *args: None)
        ctypes.cdll.LoadLibrary("libasound.so.2").snd_lib_error_set_handler(quiet_alsa.handler)
    except Exception:  # noqa: BLE001 - only cosmetics
        pass


def shared_parts(opts: dict, mqtt: Mqtt) -> dict:
    """What every microphone's listener uses together: the cameras and the general model."""
    cameras = Cameras(opts, mqtt)
    Page.cameras = cameras                   # the page lists Home Assistant's cameras
    judge = Judge(HERE / "models" / "yamnet.tflite")
    if judge.available:
        LOG.info("General model: YAMNet is ready (%d kinds of sound)", len(judge.labels))
    else:
        LOG.warning("The general model is not available: %s", judge.why)
    return {"cameras": cameras, "judge": judge}


def capture_loop(det: Detector, mqtt: Mqtt, opts: dict, mic: dict | None = None,
                 shared: dict | None = None) -> None:
    mic = mic or mic_list(opts)[0]
    shared = shared or shared_parts(opts, mqtt)
    try:
        torch.set_num_threads(1)     # the setting is per thread: this listener's own
    except Exception:  # noqa: BLE001
        pass
    cameras, judge = shared["cameras"], shared["judge"]
    tag = f"[{mic['name']}] " if mic["listed"] else ""
    heard_by = mic["name"] or None
    opinion = bool(opts.get("second_opinion", True))
    no_thunder = opts.get("reject_thunder", True) is not False   # thunder is no bark
    no_voices = opts.get("reject_voices", True) is not False     # nor is talk or music

    def tell(key: str, value: str) -> None:
        """A value of this microphone: to the page, and to its sensors."""
        STATE.mic(mic, key, value)
        if mic["first"]:
            STATE.set(key, value)
            mqtt.publish(key, value)
        if mic["listed"]:
            mqtt.publish(f"mic/{mic['id']}/{key}", value)

    def new_event() -> str:
        return STAMPS.take(mic["id"], event_stamp(), next_stamp)

    cfg = detection_settings(opts)
    threshold = cfg["threshold"]
    LOG.info("Detection: %s", cfg)
    ef = EventFilter(min_time_between_events_in_seconds=cfg["min_seconds_between_events"],
                     max_number_of_events_in_time_t=cfg["max_events_per_minute"],
                     time_t_for_max_events_seconds=60)
    recent: list[int] = []
    clips = EVENTS
    keep_events = int(opts.get("keep_events", 100))
    keep_labelled = max(0, int(opts.get("keep_labelled", 0) or 0))
    before = int(opts.get("clip_seconds_before", 15) * 100)
    after = int(opts.get("clip_seconds_after", 15) * 100)
    longest = max([cameras.plan(s)[1] for s in SOUNDS.all()] + [cameras.record])
    if longest and cameras.sound and opts.get("save_clips", True):
        # the sound clip must last as long as the videos it goes into
        after = max(after, (longest + 8) * 100)
    last_prob_pub = 0.0
    last_bark_ref = LAST_BARK
    wanted = mic["device"]
    volume = mic["volume"]
    gain = 10 ** (mic["gain_db"] / 20)
    work, windows = 0.0, 0                  # seconds the bark model took, over how many windows
    judged: list[str] = []                  # events already given to the judge
    watch = Watch()                         # the catalog sounds: which were just heard
    look_at, look_peak = 0.0, -120.0        # the general model looks twice a second
    unknown_limit = max(0, int(opts.get("unknown_noise_per_day", 20) or 0))
    unknown_last = 0.0
    global UNEXPLAINED
    if UNEXPLAINED is None:
        UNEXPLAINED = DayCount(UNEXPLAINED_FILE)       # at most that many a day, restarts included
    day_count = UNEXPLAINED
    near = NearMiss(threshold)              # barks the model almost confirmed
    near_p = 0.0
    ignoring = False                        # a bypassed sound is being listened for
    ignored_at = 0.0                        # when one was last heard
    pending: list | None = None             # a bark waiting to be compared with the bypassed sounds
    doubting_bark = False                   # corrections of barks were learned: every bark is checked
    doubt: dict[str, float] = {}
    sounds_on: list = []

    def fire_bark(p: float, doa: int | None, late: float) -> None:
        """A confirmed bark: its event, the cameras, Home Assistant. late: seconds ago."""
        nonlocal last_event_at, loud_at, saving_until, clip_event, clip_soft
        LOG.info("%sBARK p=%.2f direction=%s", tag, p, doa)
        # A bark while a clip is still being collected belongs to that
        # clip's event, so its sound and its pictures stay together.
        event = clip_event or new_event()
        last_event_at, loud_at = time.time(), 0.0
        note_event(clips, event, p, doa, max(0.0, round(len(history) / 100 - late, 1)),
                   microphone=heard_by, bypassed=None)
        cams, seconds = cameras.plan(SOUNDS.get("bark"), mic)
        cameras.on_bark(event, cams=cams, record=seconds)
        if opinion and judge.available and event not in judged:
            judged.append(event)
            del judged[:-50]
            judge_wait.append([event, 100])      # a second on, so the bark is in it
        mqtt.publish("barking", "ON")
        STATE.set("barking", "ON")
        mqtt.publish("event", {"event_type": "bark", "probability": round(p, 2),
                               "direction": doa, "microphone": heard_by}, retain=False)
        if doa is not None:
            mqtt.publish("direction", str(doa))
        last_bark = time.time()

        def _quiet(at=last_bark):
            # only the LAST bark's timer turns it off: two barks 8 s
            # apart must not end the second one 2 s after it started
            if at == last_bark_ref[0]:
                mqtt.publish("barking", "OFF")
                STATE.set("barking", "OFF")
        last_bark_ref[0] = last_bark
        threading.Timer(cfg["barking_seconds"], _quiet).start()
        if opts.get("save_clips", True) and saving_until is None:
            saving_until, clip_event, clip_soft = len(history) + after, event, False

    def second_opinion(event: str, sound: bytes) -> None:
        """Ask YAMNet what the seconds around the bark were; write it into the event."""
        try:
            stereo = np.frombuffer(sound, dtype=np.int16).reshape((-1, CHANNELS))
            mono = torch.from_numpy(stereo.astype(np.float32).mean(axis=1) / 32768.0)
            result = judge.judge(det.resample(mono).numpy())
            if not result:
                return
            path = clips / f"{event}.json"
            try:
                meta = json.loads(path.read_text())
            except (OSError, ValueError):
                meta = {}
            meta["second_opinion"] = result
            path.write_text(json.dumps(meta))
            mqtt.publish("second_opinion", str(result["verdict"]))
            mqtt.publish("second_opinion/attributes", {**result, "event": event})
            LOG.info("Second opinion on %s: %s (dog %.2f, baby cry %.2f, top %s) in %.0f ms",
                     event, result["verdict"], result["dog"], result["baby_cry"],
                     result["top"][:2], result["ms"])
        except Exception as err:  # noqa: BLE001 - an opinion must never stop the listener
            LOG.warning("Second opinion on %s failed: %s", event, err)
    while True:
        mics = real_sources()
        if mic["listed"]:
            source = CLAIMS.take(mic["id"], mics, wanted)
        else:
            source = pick_source(mics, wanted)
        if mics and mic["first"]:
            LOG.info("Microphones: %s", [f"{n} ({c} ch)" for n, c in mics.items()])
        if mics and not mic["listed"] and wanted and source and wanted.lower() not in source.lower():
            LOG.warning("No microphone matches device '%s'; using %s", wanted, source)
        if source is None:
            tell("microphone", "not connected")
            if mic["listed"] and mics:
                LOG.warning("%sNo free microphone has '%s' in its name; checking again in 30 s", tag, wanted)
            else:
                LOG.warning("%sNo microphone on the audio service - plug one in; "
                            "checking again in 30 s", tag)
            time.sleep(30)
            continue
        was = source_volume(source)
        if volume > 0:
            set_source_volume(source, volume)
        LOG.info("%sMicrophone volume: %s%s%s", tag, was or "unknown",
                 f", set to {volume}%" if volume > 0 else " (left as it is)",
                 f", software gain {mic['gain_db']} dB" if gain != 1 else "")
        pa = None
        if mic["listed"]:
            # several at once: each is recorded by name, through the audio service's recorder
            try:
                stream, name = Recorder(source, FS, CHANNELS), "parec"
            except OSError as err:
                LOG.warning("%sCould not start the recorder: %s; retrying in 30 s", tag, err)
                CLAIMS.release(mic["id"])
                time.sleep(30)
                continue
        else:
            import pyaudio

            quiet_alsa()
            os.environ["PULSE_SOURCE"] = source      # record THAT mic, not the default
            pa = pyaudio.PyAudio()
            idx, name = find_device(pa, wanted)
            if idx is None:
                tell("microphone", "not connected")
                LOG.warning("No microphone found - plug one in; retrying in 30 s")
                pa.terminate()
                time.sleep(30)
                continue
            try:
                stream = pa.open(format=pyaudio.paInt16, channels=CHANNELS, rate=FS,
                                 frames_per_buffer=CHUNK, input=True, input_device_index=idx)
            except Exception as err:  # noqa: BLE001
                LOG.warning("Could not open %s: %s; retrying in 30 s", name, err)
                pa.terminate()
                time.sleep(30)
                continue
        tell("microphone", source)
        has_direction = mics.get(source, 1) >= 2
        LOG.info("%sListening on %s (via %s), %s", tag, source, name,
                 "with direction" if has_direction else
                 "one channel: barks are detected, direction is not available")
        if not has_direction and mic["first"]:
            mqtt.publish("direction", "None")   # HA: unknown
        checked = time.time()
        history: list[bytes] = []
        block: list[bytes] = []
        saving_until = None
        clip_event = None        # the event whose sound clip is being collected
        clip_soft = False        # that event announced nothing (unknown, almost, bypassed)
        pending = None
        judge_wait: list[list] = []          # [event, chunks still to wait]
        background = None                    # the room's usual level, dB (follows slowly)
        heard_since = time.time()            # the first half minute only teaches the level
        loud_at = 0.0                        # when a loud, so far unexplained sound began
        last_event_at = 0.0
        loudest = 0                          # the loudest sample since the level was last sent
        loudest_ever, listening_since, quiet_warned = 0, time.time(), False
        try:
            while True:
                data = stream.read(CHUNK, exception_on_overflow=False)
                samples = np.frombuffer(data, dtype=np.int16)
                if gain != 1:
                    samples = np.clip(samples.astype(np.float32) * gain, -32768, 32767).astype(np.int16)
                    data = samples.tobytes()
                loudest = max(loudest, int(np.abs(samples.astype(np.int32)).max()) if samples.size else 0)
                for waiting in judge_wait[:]:
                    waiting[1] -= 1
                    if waiting[1] <= 0:
                        judge_wait.remove(waiting)
                        threading.Thread(target=second_opinion, daemon=True,
                                         args=(waiting[0], b"".join(history[-300:]))).start()
                if time.time() - checked > 60:          # unplugged? pulse would go on
                    checked = time.time()                # feeding silence, not an error
                    if source not in real_sources():
                        raise OSError(f"{source} is gone")
                history.append(data)
                if LONGREC is not None:
                    LONGREC.feed(mic["id"], data)
                if saving_until is None and len(history) > before:
                    del history[:len(history) - before]
                block.append(data)
                if len(block) < BLOCKS_PER_WINDOW:
                    continue
                stereo = np.frombuffer(b"".join(block), dtype=np.int16).reshape((-1, CHANNELS)).T
                block = []
                # -- clips nobody asked the model for: the Record button, and a loud
                #    sound that no sound was recognised in (examples for new sounds)
                started = None
                window_db = level_db(stereo.astype(np.float32) / 32768.0)
                if saving_until is None:
                    if RECORD.take(mic["id"]):
                        started = "manual"
                    elif unknown_limit > 0 and background is not None and time.time() - heard_since > 30:
                        if window_db > background + 20 and window_db > -30 and not loud_at:
                            loud_at = time.time()
                        if loud_at and time.time() - loud_at >= 1.0:
                            # a second on and still no event of a known sound: unexplained
                            recent_event = time.time() - last_event_at < 5
                            if (not recent_event and time.time() - unknown_last > 60
                                    and time.time() - ignored_at > BYPASS_AROUND
                                    and day_count.take(unknown_limit)):
                                unknown_last = time.time()
                                started = "unknown"
                            loud_at = 0.0
                else:
                    RECORD.take(mic["id"])            # a clip is being collected already
                # -- a bark the model almost confirmed, a second ago, and no event since
                almost = near.due(time.time(), last_event_at, saving_until is not None or bool(started))
                if almost is not None and unknown_limit > 0 and time.time() - ignored_at > BYPASS_AROUND:
                    if day_count.take(unknown_limit):
                        started, near_p, loud_at = "near", almost, 0.0
                if background is None:
                    background = window_db
                elif not loud_at:
                    background += 0.005 * (window_db - background)
                # -- the catalog sounds: twice a second the general model is shown the
                #    last second, when that second stands out from the room at all
                look_peak = max(look_peak, window_db)
                if judge.available and time.time() - look_at >= 0.5:
                    learned = learned_now()
                    sounds_on, peak_db = listening(SOUNDS.all(), learned), look_peak
                    ignoring = any(s.get("ignore") for s in sounds_on)
                    doubting_bark = TRAINER is not None and "bark" in TRAINER.doubting()
                    look_at, look_peak = time.time(), -120.0
                    heard_now = []
                    if sounds_on and worth_asking(peak_db, background) and len(history) >= 98:
                        second = np.frombuffer(b"".join(history[-98:]), dtype=np.int16).reshape((-1, CHANNELS))
                        mono = torch.from_numpy(second.astype(np.float32).mean(axis=1) / 32768.0)
                        scores, numbers = judge.look(det.resample(mono).numpy()[-WINDOW:])
                        own = TRAINER.scores(numbers[0]) if learned and len(numbers) else {}
                        doubt = TRAINER.doubts(numbers[0]) if TRAINER is not None and len(numbers) else {}
                        heard_now = watch.update(sounds_on, scores, judge.index, look_at, own)
                    elif sounds_on:
                        watch.miss(sounds_on)
                    for sound, score in heard_now:
                        unsure = not sound.get("ignore") and doubt.get(sound["id"], 0.0) >= SURE
                        if sound.get("ignore") or unsure:
                            # a bypassed sound: nothing is announced, the moment is kept as
                            # an event apart. A bark beside it is judged by itself, below.
                            # The same for a sound that the corrections people gave say this
                            # second is not ("not:<sound>"): relabelling it teaches further.
                            mark = f"not:{sound['id']}" if unsure else sound["id"]
                            if unsure:
                                score = doubt[sound["id"]]
                            ignored_at, loud_at = time.time(), 0.0
                            if clip_event is None or clip_soft:
                                event = clip_event or new_event()
                                last_event_at = time.time()
                                note_event(clips, event, score, None, round(len(history) / 100, 1),
                                           kind=sound["id"], microphone=heard_by, bypassed=mark)
                                LOG.info("%sBYPASSED %s (%.2f): event %s", tag, mark, score, event)
                                if opts.get("save_clips", True) and saving_until is None:
                                    saving_until, clip_event, clip_soft = len(history) + after, event, True
                            else:
                                LOG.info("%sBYPASSED %s (%.2f), inside event %s", tag, mark, score, clip_event)
                            continue
                        event = clip_event or new_event()
                        last_event_at, loud_at = time.time(), 0.0
                        note_event(clips, event, score, None, round(len(history) / 100, 1), kind=sound["id"],
                                   microphone=heard_by, bypassed=None)
                        LOG.info("%sHEARD %s (%.2f): event %s", tag, sound["id"], score, event)
                        cams, seconds = cameras.plan(sound, mic)
                        cameras.on_bark(event, cams=cams, record=seconds)
                        mqtt.pulse(sound["id"], cfg["barking_seconds"])
                        mqtt.publish("event", {"event_type": sound["id"], "probability": round(score, 2),
                                               "direction": None, "microphone": heard_by}, retain=False)
                        if opts.get("save_clips", True) and saving_until is None:
                            saving_until, clip_event, clip_soft = len(history) + after, event, False
                if started:
                    event = new_event()
                    if started == "near":
                        note_event(clips, event, round(near_p, 2), None,
                                   max(0.0, round(len(history) / 100 - 1, 1)), kind=started,
                                   microphone=heard_by)
                        LOG.info("%sAlmost a bark (%.2f, the threshold is %.2f): clip %s",
                                 tag, near_p, threshold, event)
                    else:
                        note_event(clips, event, 0.0, None, round(len(history) / 100, 1), kind=started,
                                   microphone=heard_by)
                        LOG.info("%s clip %s", "Recorded on request:" if started == "manual"
                                 else "A loud sound nothing recognised:", event)
                    saving_until, clip_event, clip_soft = len(history) + after, event, started != "manual"
                    if opinion and judge.available:
                        judge_wait.append([event, 100])
                began = time.perf_counter()
                p = det.probability(stereo)
                work, windows = work + time.perf_counter() - began, windows + 1
                if p is None:
                    continue
                peak = STATE.add_prob(mic, p)
                now = time.time()
                if now - last_prob_pub >= 2:
                    if mic["first"]:
                        mqtt.publish("probability", f"{peak * 100:.0f}")
                    if mic["listed"]:
                        mqtt.publish(f"mic/{mic['id']}/probability", f"{peak * 100:.0f}")
                    last_prob_pub = now
                    level = level_db(np.array([loudest / 32768.0]))
                    tell("level", f"{level:.0f}")
                    STATE.mic(mic, "work_ms", round(1000 * work / max(windows, 1), 1))
                    work, windows = 0.0, 0
                    loudest_ever, loudest = max(loudest_ever, loudest), 0
                    if not quiet_warned and now - listening_since > 180:
                        quiet_warned = True
                        heard = level_db(np.array([loudest_ever / 32768.0]))
                        if heard < -30:
                            LOG.warning(
                                tag + "The microphone is very quiet: the loudest moment in 3 minutes was "
                                "%.0f dB (0 dB is full scale; the model was trained near 0). Barks "
                                "this quiet are judged badly. Try a higher microphone_volume or "
                                "gain_db (about %d) and listen to a clip: both raise the noise as "
                                "well, so moving the microphone closer helps more",
                                heard, suggested_gain(heard))
                recent = (recent + [1 if p >= threshold else 0])[-cfg["confirm_windows"]:]
                near.heard(p, now)
                if sum(recent) >= cfg["confirm_hits"] and ef.fire():   # the original: 3 of 5
                    doa = det.direction(stereo) if has_direction else None
                    near.confirmed()
                    if (ignoring or doubting_bark or no_thunder or no_voices) and judge.available:
                        if pending is None:
                            pending = [now, p, doa]      # announced unless it is a bypassed sound itself
                    else:
                        fire_bark(p, doa, 0.0)
                if pending is not None and now - pending[0] >= BYPASS_WAIT:
                    # the second with the bark in its middle: is it one of the bypassed sounds?
                    waited, pending, same = pending, None, None
                    if len(history) >= 98:
                        second = np.frombuffer(b"".join(history[-98:]), dtype=np.int16).reshape((-1, CHANNELS))
                        mono = torch.from_numpy(second.astype(np.float32).mean(axis=1) / 32768.0)
                        scores, numbers = judge.look(det.resample(mono).numpy()[-WINDOW:])
                        own = TRAINER.scores(numbers[0]) if TRAINER is not None and len(numbers) else {}
                        same = same_sound(sounds_on, scores, judge.index, own)
                        if same is None and TRAINER is not None and len(numbers):
                            # not a bypassed sound: do the corrections say it is no bark?
                            unsure_p = TRAINER.doubts(numbers[0]).get("bark", 0.0)
                            if unsure_p >= SURE:
                                same = ({"id": "not:bark"}, unsure_p)
                        if same is None and no_thunder:
                            # thunder (or a bang like it) more than a dog: no bark
                            bang = not_a_dog(scores, judge.index)
                            if bang is not None:
                                LOG.info("%sA bark (p=%.2f) sounds like %s (%.2f)", tag, waited[1], *bang)
                                same = ({"id": "not:bark"}, bang[1])
                        if same is None and no_voices:
                            # people talking, a television, music - and hardly a dog
                            talk = voices(scores, judge.index)
                            if talk is not None:
                                LOG.info("%sA bark (p=%.2f) sounds like %s (%.2f)", tag, waited[1], *talk)
                                same = ({"id": "not:bark"}, talk[1])
                    if same is None:
                        fire_bark(waited[1], waited[2], now - waited[0])
                    else:
                        ignored_at, loud_at = now, 0.0
                        LOG.info("%sA bark (p=%.2f) is %s (%.2f): bypassed", tag, waited[1], same[0]["id"], same[1])
                        if clip_event is None or clip_soft:
                            event = clip_event or new_event()
                            last_event_at = now
                            note_event(clips, event, same[1], None,
                                       max(0.0, round(len(history) / 100 - (now - waited[0]), 1)),
                                       kind=doubted(same[0]["id"]) or same[0]["id"], microphone=heard_by,
                                       bypassed=same[0]["id"])
                            if opts.get("save_clips", True) and saving_until is None:
                                saving_until, clip_event, clip_soft = len(history) + after, event, True
                if saving_until is not None and len(history) >= saving_until:
                    clips.mkdir(parents=True, exist_ok=True)
                    path = clips / f"{clip_event}.wav"
                    with wave.open(str(path), "wb") as wf:
                        wf.setnchannels(CHANNELS)
                        wf.setsampwidth(2)
                        wf.setframerate(FS)
                        wf.writeframes(b"".join(history))
                    LOG.info("Saved %s", path)
                    gone = prune_events(clips, keep_events, keep_labelled)
                    if gone:
                        LOG.info("Removed %d old event(s) (keep_events)", gone)
                    saving_until = None
                    clip_event = None
                    clip_soft = False
        except Exception as err:  # noqa: BLE001 - unplugged mid-run: start over
            LOG.warning("%sMicrophone lost (%s); looking again in 10 s", tag, err)
            tell("microphone", "not connected")
            CLAIMS.release(mic["id"])
            try:
                stream.close()
            finally:
                if pa is not None:
                    pa.terminate()
            time.sleep(10)


# -- the web page (ingress) -------------------------------------------------------------------

# Home Assistant's ingress gateway. The page shows recordings of the home, so it answers
# nobody else: every App on the machine shares the internal network and could otherwise
# read them with no login. Ingress itself only forwards requests of a logged-in user.
INGRESS_ONLY = frozenset({"172.30.32.2"})


class Page(BaseHTTPRequestHandler):
    threshold = 0.88            # set in main(), shown as the line on the page's bar
    cameras = None              # the Cameras object, once the listener has made it
    mqtt = None                 # the Mqtt object: told when the list of sounds changes
    allowed: frozenset | None = INGRESS_ONLY     # None = anyone (the tests)

    def log_message(self, *args):   # quiet: the page polls every 2 s
        pass

    def _send(self, code: int, kind: str, body: bytes) -> None:
        self.send_response(code)
        self.send_header("Content-type", kind)
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.allowed is not None and self.client_address[0] not in self.allowed:
            self._send(403, "text/plain", b"only through Home Assistant")
            return
        path = self.path.split("?")[0].rstrip("/")
        if path in ("", "/index.html"):
            self._send(200, "text/html", (HERE / "html" / "main.html").read_bytes())
        elif path.endswith("/api/bark") or path == "/api/bark":
            with STATE.lock:
                probs = list(STATE.probs)
                vals = dict(STATE.values)
            self._send(200, "application/json", json.dumps({
                "datetime": dt.datetime.now().isoformat(),
                "bark_probability": max(probs[-16:]) if probs else 0,
                "threshold": self.threshold,
                "microphone": vals.get("microphone"),
                "level": vals.get("level"),
                "microphones": STATE.mic_rows(),
                "languages": LANGUAGES,
                "version": os.environ.get("SENTRY_VERSION"),
                "self_test": vals.get("self_test")}).encode())
        elif path.endswith("/api/microphones"):
            found = [{"source": name, "name": short_name(name), "channels": ch}
                     for name, ch in MIC_SOURCES().items()]
            self._json(200, {"rows": load_rows(MIC_ROWS) or [], "found": found, "general": MIC_GENERAL,
                             "listening": [{"name": m["name"], "device": m["device"]} for m in MICS]})
        elif path.endswith("/api/sounds") or path == "/api/sounds":
            cams = self.cameras
            self._json(200, {"sounds": SOUNDS.all(), "labels": SOUNDS.labels(), "other": OTHER,
                             "catalog": SOUNDS.catalog, "languages": LANGUAGES,
                             "names": {lang: names for lang, names in NAMES.items() if lang in LANGUAGES},
                             "training": TRAINER.status() if TRAINER is not None else {},
                             "corrections": TRAINER.corrections() if TRAINER is not None else {},
                             "cameras": cams.available() if cams is not None else [],
                             "default_cameras": cams.cams if cams is not None else [],
                             "default_video": bool(cams.record) if cams is not None else False})
        elif path.endswith("/api/profile"):
            # for looking into the App's processor use: api/profile?seconds=10
            try:
                seconds = float(self.path.partition("seconds=")[2] or 10)
            except ValueError:
                seconds = 10.0
            self._json(200, where_time_goes(max(1.0, min(30.0, seconds))))
        elif path.endswith("/api/like"):
            # which learned sound an event's clip is most like: api/like?id=<event>
            event = self.path.partition("id=")[2].split("&")[0]
            known = bool(EVENT_RE.match(event + ".wav")) and (EVENTS / f"{event}.wav").is_file()
            self._json(200, {"scores": TRAINER.like(event) if known and TRAINER is not None else {}})
        elif path.endswith("/api/longrec") or path == "/api/longrec":
            st = LONGREC.status() if LONGREC is not None else {"on": False}
            rec = LONGREC.recordings() if LONGREC is not None else []
            self._send(200, "application/json", json.dumps({**st, "recordings": rec}).encode())
        elif path.endswith("/api/events") or path == "/api/events":
            self._send(200, "application/json", json.dumps(list_events(EVENTS)).encode())
        elif "/media/" in path or path.startswith("media/"):
            name, query = path.rsplit("media/", 1)[1], self.path.partition("?")[2]
            if "wave=1" in query:
                m = EVENT_RE.match(name)
                clip = EVENTS / name
                shape = None
                if m and m[4] == "wav" and clip.is_file():
                    try:
                        shape = clip_wave(clip)
                    except OSError:
                        shape = None
                self._json(200 if shape else 404, shape or {"ok": False})
            else:
                self._file(name, loud="loud=1" in query)
        else:
            self._send(404, "text/plain", b"not found")

    def do_POST(self):
        """api/label, api/sounds, api/record, api/train, api/microphones -- JSON in, JSON out."""
        # The body is taken before any answer: a reply sent while the caller is still
        # writing reaches it as a broken connection instead of the status.
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            length = 0
        raw = self.rfile.read(min(length, 4000)) if length > 0 else b""
        if self.allowed is not None and self.client_address[0] not in self.allowed:
            self._send(403, "text/plain", b"only through Home Assistant")
            return
        path = self.path.split("?")[0].rstrip("/")
        route = next((r for r in ("label", "sounds", "record", "train", "microphones", "longrec")
                      if path.endswith("/api/" + r)), None)
        if route is None:
            self._send(404, "text/plain", b"not found")
            return
        try:
            body = json.loads(raw) if raw else {}
            if not isinstance(body, dict) or length > 4000:
                raise ValueError("body")
        except ValueError:
            self._json(400, {"ok": False, "error": "bad request"})
            return
        if route == "label":
            event, label = body.get("id"), body.get("label")
            meta = set_label(EVENTS, event, label) if isinstance(event, str) else None
            if meta is None:
                self._json(400, {"ok": False, "error": "unknown event or label"})
                return
            LOG.info("Event %s labelled %s", event, label)
            if TRAINER is not None:
                TRAINER.request()                 # learn again, once the labelling pauses
            self._json(200, {"ok": True, "id": event, "label": meta.get("label")})
        elif route == "train":
            if TRAINER is not None:
                TRAINER.request(now=True)
            self._json(200, {"ok": TRAINER is not None})
        elif route == "record":
            RECORD.ask([m["id"] for m in MICS] or ["main"])
            self._json(200, {"ok": True})
        elif route == "longrec":
            if not isinstance(body.get("on"), bool):
                self._json(400, {"ok": False, "error": "on: true or false"})
                return
            st = long_switch(body["on"])
            self._json(200, {"ok": st.get("on") == body["on"], **st})
        elif route == "microphones":
            rows = clean_rows(body.get("rows"))
            if rows is None:
                self._json(400, {"ok": False, "error": "bad request"})
                return
            try:
                save_rows(MIC_ROWS, rows)
            except OSError as err:
                self._json(500, {"ok": False, "error": str(err)})
                return
            LOG.info("Microphones chosen on the page: %s; restarting to use them",
                     [r["name"] or r["device"] for r in rows] or "all that are found")
            self._json(200, {"ok": True, "rows": rows, "restarting": RESTART is not None})
            if RESTART is not None:
                threading.Timer(1.0, RESTART).start()
        else:
            self._sounds(body)

    def _json(self, code: int, payload: dict) -> None:
        self._send(code, "application/json", json.dumps(payload).encode())

    def _sounds(self, body: dict) -> None:
        """Add a sound (from the catalog or one of your own), change one, or remove one."""
        action = body.get("action")
        if action == "add" and isinstance(body.get("name"), str):
            classes = body.get("classes") if isinstance(body.get("classes"), list) else []
            sound, why = SOUNDS.add(body["name"], classes)
            if sound is not None and isinstance(body.get("names"), dict):
                sound, why = SOUNDS.update(sound["id"], {"names": body["names"]})
            if sound is not None and body.get("ignore") is True:
                # a noise named from an event, to be bypassed once it is learned
                sound, why = SOUNDS.update(sound["id"], {"ignore": True})
            if sound is not None and body.get("enabled") is False and sound.get("enabled"):
                # added only to label an event with: not listened for until switched on
                sound, why = SOUNDS.update(sound["id"], {"enabled": False})
        elif action == "update" and isinstance(body.get("id"), str):
            sound, why = SOUNDS.update(body["id"], body)
        elif action == "remove" and isinstance(body.get("id"), str):
            done, why = SOUNDS.remove(body["id"])
            sound = {"id": body["id"]} if done else None
        else:
            sound, why = None, "bad request"
        if sound is None:
            self._json(400, {"ok": False, "error": why})
            return
        LOG.info("Sounds: %s %s", action, sound.get("id"))
        if action == "remove" and TRAINER is not None:
            TRAINER.forget(sound["id"])
        if self.mqtt is not None:
            if action == "remove":
                self.mqtt.forget_sound(sound["id"])
            self.mqtt.announce_sounds()
        self._json(200, {"ok": True, "sound": sound, "sounds": SOUNDS.all(), "labels": SOUNDS.labels()})

    KINDS = {"wav": "audio/wav", "jpg": "image/jpeg", "mp4": "video/mp4", "json": "application/json"}

    def _file(self, name: str, loud: bool = False) -> None:
        """One event file, with Range support (video players ask for byte ranges).

        loud: a sound clip is sent made louder for listening (see loud_wav).
        """
        m = EVENT_RE.match(name)                 # also keeps the name inside the folder
        path = EVENTS / name
        if not m or not path.is_file():
            self._send(404, "text/plain", b"not found")
            return
        made = None
        if loud and m[4] == "wav":
            try:
                made = loud_clip(path)
            except OSError:
                made = None
        size = path.stat().st_size if made is None else len(made)
        span = parse_range(self.headers.get("Range"), size)
        if span is None:
            self.send_response(416)
            self.send_header("Content-Range", f"bytes */{size}")
            self.end_headers()
            return
        start, end, partial = span
        self.send_response(206 if partial else 200)
        self.send_header("Content-type", self.KINDS[m[4]])
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Content-Length", str(end - start + 1))
        if partial:
            self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
        self.end_headers()
        try:
            if made is not None:
                self.wfile.write(made[start:end + 1])
                return
            with path.open("rb") as f:
                f.seek(start)
                left = end - start + 1
                while left > 0:
                    chunk = f.read(min(65536, left))
                    if not chunk:
                        break
                    self.wfile.write(chunk)
                    left -= len(chunk)
        except OSError:
            pass                                  # the player closed the connection


LOUD_PEAK = 0.9          # a clip played on the page has its loudest moment brought to this
LOUD_MOST = 40.0         # ... but is never made more than this many times louder (32 dB)
_LOUD: dict[str, tuple[float, bytes]] = {}     # the last few, so seeking does not redo the work
_LOUD_LOCK = threading.Lock()


def loud_wav(data: bytes) -> bytes:
    """A sound clip made as loud as it can be without distortion, for listening.

    A quiet microphone gives clips nobody can hear on a phone. The file that is
    kept (and learned from) stays as recorded; this is only what the page plays.
    Anything that is not 16-bit PCM is given back as it is.
    """
    import io as _io
    try:
        with wave.open(_io.BytesIO(data), "rb") as wf:
            params = wf.getparams()
            if params.sampwidth != 2:
                return data
            samples = np.frombuffer(wf.readframes(wf.getnframes()), dtype=np.int16)
    except (wave.Error, EOFError, ValueError):
        return data
    peak = int(np.abs(samples.astype(np.int32)).max()) if samples.size else 0
    if peak == 0:
        return data
    times = min(LOUD_MOST, LOUD_PEAK * 32767 / peak)
    if times < 1.2:
        return data
    louder = np.clip(samples.astype(np.float32) * times, -32768, 32767).astype(np.int16)
    out = _io.BytesIO()
    with wave.open(out, "wb") as wf:
        wf.setparams(params)
        wf.writeframes(louder.tobytes())
    return out.getvalue()


def wave_shape(data: bytes, points: int = 240) -> dict | None:
    """The outline of a sound clip, for drawing its wave: `points` heights from 0 to 1.

    Each height is the loudest moment of its slice of the clip, against the loudest
    of the whole clip - so a quiet recording still shows its shape. None when the
    data is not a 16-bit PCM wav.
    """
    import io as _io
    try:
        with wave.open(_io.BytesIO(data), "rb") as wf:
            if wf.getsampwidth() != 2:
                return None
            channels, rate, frames = wf.getnchannels(), wf.getframerate(), wf.getnframes()
            samples = np.frombuffer(wf.readframes(frames), dtype=np.int16)
    except (wave.Error, EOFError, ValueError):
        return None
    if not samples.size or not rate:
        return None
    loud = np.abs(samples.reshape((-1, channels)).astype(np.int32)).max(axis=1)
    points = max(1, min(points, loud.size))
    edges = np.linspace(0, loud.size, points + 1).astype(int)
    heights = np.array([loud[a:b].max() if b > a else 0 for a, b in zip(edges[:-1], edges[1:])], dtype=np.float64)
    top = float(heights.max())
    return {"seconds": round(loud.size / rate, 2),
            "peak_db": round(20 * float(np.log10(max(top, 1.0) / 32768.0)), 1),
            "peaks": [round(float(h) / top, 3) if top else 0.0 for h in heights]}


_WAVES: dict[str, tuple[float, dict | None]] = {}


def clip_wave(path: Path) -> dict | None:
    """wave_shape of a file, remembered (a shape is small; the last 200 are kept)."""
    stamp = path.stat().st_mtime
    with _LOUD_LOCK:
        kept = _WAVES.get(path.name)
        if kept and kept[0] == stamp:
            return kept[1]
    shape = wave_shape(path.read_bytes())
    with _LOUD_LOCK:
        _WAVES[path.name] = (stamp, shape)
        for old in list(_WAVES)[:-200]:
            del _WAVES[old]
    return shape


def loud_clip(path: Path) -> bytes:
    """loud_wav of a file, remembered for the last few files."""
    stamp = path.stat().st_mtime
    with _LOUD_LOCK:
        kept = _LOUD.get(path.name)
        if kept and kept[0] == stamp:
            return kept[1]
    data = loud_wav(path.read_bytes())
    with _LOUD_LOCK:
        _LOUD[path.name] = (stamp, data)
        for old in list(_LOUD)[:-4]:
            del _LOUD[old]
    return data


def os_threads() -> dict[int, tuple[str, float]]:
    """Every thread of the process as the system sees it: {id: (name, processor seconds)}.

    This includes the threads libraries start on their own, which Python cannot see.
    Empty where /proc is not there.
    """
    out: dict[int, tuple[str, float]] = {}
    try:
        ticks = float(os.sysconf("SC_CLK_TCK"))
        for task in Path("/proc/self/task").iterdir():
            try:
                stat = (task / "stat").read_text()
                name = stat[stat.index("(") + 1:stat.rindex(")")]
                rest = stat[stat.rindex(")") + 2:].split()
                out[int(task.name)] = (name, (int(rest[11]) + int(rest[12])) / ticks)
            except (OSError, ValueError, IndexError):
                continue
    except (OSError, ValueError, AttributeError):
        return {}
    return out


def where_time_goes(seconds: float = 10.0, step: float = 0.02) -> dict:
    """Where the App's processor time goes, measured for a few seconds.

    For every Python thread: how much processor it used, and the lines it was
    most often found at. What the process used beyond its Python threads is the
    work of native threads (the models' and the audio libraries' own).
    """
    import sys

    def thread_cpu(ident: int) -> float | None:
        try:
            return time.clock_gettime(time.pthread_getcpuclockid(ident))
        except (AttributeError, OSError, ValueError):
            return None                       # not Linux, or the thread ended

    me = threading.get_ident()
    names = {t.ident: t.name for t in threading.enumerate() if t.ident != me}
    python_ids = {t.native_id: t.name for t in threading.enumerate()}
    system_before = os_threads()
    before = {ident: thread_cpu(ident) for ident in names}
    cpu0, wall0 = time.process_time(), time.time()
    seen: dict[tuple[str, str], int] = {}
    samples = 0
    while time.time() - wall0 < seconds:
        for ident, frame in sys._current_frames().items():
            if ident in names:
                where = f"{Path(frame.f_code.co_filename).name}:{frame.f_lineno} {frame.f_code.co_name}"
                seen[(names[ident], where)] = seen.get((names[ident], where), 0) + 1
        samples += 1
        time.sleep(step)
    wall = max(time.time() - wall0, 1e-6)
    threads = {}
    for ident, name in names.items():
        after = thread_cpu(ident)
        if after is not None and before.get(ident) is not None:
            threads[name] = round(100 * (after - before[ident]) / wall, 1)
    top = sorted(seen.items(), key=lambda item: -item[1])[:25]
    system = []
    for ident, (name, used) in os_threads().items():
        spent = used - system_before.get(ident, (name, 0.0))[1]
        if spent > 0.002 * wall:
            system.append([python_ids.get(ident, name), ident, round(100 * spent / wall, 1)])
    system.sort(key=lambda row: -row[2])
    return {"seconds": round(wall, 1), "samples": samples,
            "process_percent": round(100 * (time.process_time() - cpu0) / wall, 1),
            "threads_percent": threads, "system_threads_percent": system[:20],
            "found_at": [[name, where, round(100 * n / max(samples, 1), 1)] for (name, where), n in top]}


def parse_range(header: str | None, size: int) -> tuple[int, int, bool] | None:
    """HTTP Range -> (first byte, last byte, partial?); None when it cannot be served."""
    if not header or not header.startswith("bytes=") or "," in header:
        return (0, max(size - 1, 0), False)
    first, _, last = header[6:].partition("-")
    try:
        if first:
            start, end = int(first), int(last) if last else size - 1
        else:
            start, end = max(0, size - int(last)), size - 1
    except ValueError:
        return None
    end = min(end, size - 1)
    return (start, end, True) if 0 <= start <= end else None


def main() -> None:
    # Before any model runs (the Dockerfile sets the same; this covers other ways of starting).
    os.environ.setdefault("OMP_NUM_THREADS", "1")
    os.environ.setdefault("OMP_WAIT_POLICY", "PASSIVE")
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    opts = load_options()
    LOG.info("Starting Sound Sentry (threshold %.2f)", float(opts.get("threshold", 0.88)))
    Page.threshold = detection_settings(opts)["threshold"]
    global SOUNDS  # noqa: PLW0603 - the one list, now with YAMNet's catalog
    catalog: list[str] = []
    try:
        import zipfile

        with zipfile.ZipFile(HERE / "models" / "yamnet.tflite") as packed:
            catalog = packed.read(packed.namelist()[0]).decode().splitlines()
    except Exception as err:  # noqa: BLE001 - without it sounds are your own only
        LOG.warning("No sound catalog: %s", err)
    SOUNDS = Sounds(Path("/data/sounds.json"), catalog)
    global NAMES, LANGUAGES  # noqa: PLW0603
    NAMES = catalog_names(HERE / "models", catalog)
    LANGUAGES = page_languages(opts)
    LOG.info("Page languages: %s", LANGUAGES)
    LOG.info("Sounds: %s", [f"{s['id']} ({s['source']}{'' if s['enabled'] else ', off'})"
                            for s in SOUNDS.all()])
    moved = move_old_events(OLD_EVENTS, EVENTS)
    if moved:
        LOG.info("Moved %d event file(s) from %s to %s", moved, OLD_EVENTS, EVENTS)
    try:
        torch.set_num_threads(1)     # tiny tensors: more threads only cost time
    except Exception:  # noqa: BLE001
        pass
    global MICS, GONE_MICS  # noqa: PLW0603 - read by MQTT's announce and the page
    chosen = load_rows(MIC_ROWS)
    if chosen is not None:
        opts["microphones"] = chosen             # the page's choice
    MIC_GENERAL.update(volume=int(opts.get("microphone_volume") or 0), gain_db=int(opts.get("gain_db") or 0))
    global RESTART  # noqa: PLW0603
    RESTART = restart_self
    MICS = mic_list(opts, list(real_sources()))
    remembered = Path("/data/microphones.json")
    try:
        GONE_MICS = gone_topics([str(i) for i in json.loads(remembered.read_text())], MICS)
    except (OSError, ValueError, TypeError):
        GONE_MICS = []
    try:
        remembered.write_text(json.dumps([m["id"] for m in MICS if m["listed"]]))
    except OSError:
        pass
    if MICS[0]["listed"]:
        LOG.info("Microphones%s: %s", " chosen" if opts.get("microphones") else " (all that were found)",
                 [f"{m['name']} ('{m['device']}')" for m in MICS])
    det = Detector()
    global LONGREC  # noqa: PLW0603 - fed by the listeners, switched by MQTT and the page
    holder: dict = {}
    LONGREC = LongRecording(EVENTS / "recordings", FS, CHANNELS, ffmpeg_exe,
                            max_minutes=int(opts.get("long_record_max_minutes", 240) or 240),
                            keep=int(opts.get("long_record_keep", 20) or 0),
                            denoise=int(opts.get("long_record_denoise", 20) if opts.get("long_record_denoise") is not None else 20),
                            log=lambda text: LOG.info("Long recording: %s", text),
                            changed=lambda: holder["mqtt"].long_state() if "mqtt" in holder else None)
    mqtt = Mqtt()
    holder["mqtt"] = mqtt
    Page.mqtt = mqtt
    result = self_test(det, float(opts.get("threshold", 0.88)))
    summary = (f"found {result['found']}/{result['barks']} barks, {result['false_alarms']} false alarms"
               if result.get("ok") else f"failed: {result.get('why')}")
    LOG.info("Self-test on the sample recording: %s", summary)
    STATE.set("self_test", summary)
    mqtt.publish("self_test", summary)
    mqtt.publish("self_test/attributes", result)
    shared = shared_parts(opts, mqtt)
    global TRAINER  # noqa: PLW0603 - asked by the listeners, the page and MQTT's announce
    if shared["judge"].available:
        resample = T.Resample(FS, MODEL_FS, dtype=torch.float32)   # its own: used from another thread
        TRAINER = Trainer(
            Path("/data/models"), lambda: labelled_clips(EVENTS),
            lambda clip: clip_vectors(EVENTS, clip, shared["judge"],
                                      lambda mono: resample(torch.from_numpy(mono)).numpy()),
            lambda: [s["id"] for s in SOUNDS.all() if s["source"] == "trained"],
            changed=mqtt.announce_sounds, log=lambda text: LOG.info("Learning: %s", text),
            kinds=lambda: event_kinds(EVENTS),
            corrected=corrected_sounds if opts.get("learn_from_corrections", True) else None)
        if TRAINER.doubting():
            LOG.info("Corrections in use (an event that is surely not the sound is not announced): %s",
                     sorted(TRAINER.doubting()))
        if TRAINER.ready():
            LOG.info("Learned sounds in use: %s", sorted(TRAINER.ready()))
            mqtt.announce_sounds()
    for mic in MICS:        # a listener, with a model of its own, for every microphone
        threading.Thread(target=capture_loop, daemon=True, name=f"listen-{mic['id']}",
                         args=(det if mic["first"] else Detector(), mqtt, opts, mic, shared)).start()
    ThreadingHTTPServer(("", 8000), Page).serve_forever()


if __name__ == "__main__":
    main()
