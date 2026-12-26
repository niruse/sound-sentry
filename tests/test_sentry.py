"""Checks that need no microphone, model or Home Assistant.

Run:  python tests/test_sentry.py sound_sentry/rootfs/opt/sound_sentry
"""
import os
import pathlib
import sys
import tempfile
import threading
import time
import types
import urllib.request
from http.server import ThreadingHTTPServer

# torch is not needed for what is tested here; numpy is, where it is installed
for m in ("torch", "torchaudio", "torchaudio.transforms"):
    sys.modules.setdefault(m, types.ModuleType(m))
try:
    import numpy  # noqa: F401
except ImportError:
    sys.exit("these tests need numpy: pip install numpy")
sys.path.insert(0, sys.argv[1])
os.environ["SUPERVISOR_TOKEN"] = "test-token"
import sentry  # noqa: E402
import sounds as sounds_mod  # noqa: E402

CATALOG = ["Speech", "Dog", "Bark", "Baby cry, infant cry", "Doorbell", "Glass"]
sentry.SOUNDS = sounds_mod.Sounds(pathlib.Path(tempfile.mkdtemp()) / "sounds.json", CATALOG)

# -- microphones
out = ("0\tauto_null.monitor\tmodule-null-sink.c\ts16le 2ch 44100Hz\tSUSPENDED\n"
       "1\talsa_output.x.monitor\tm\ts16le 2ch 48000Hz\tIDLE\n"
       "2\talsa_input.usb-Andrea-00.analog-stereo\tmodule-alsa-card.c\ts16le 2ch 44100Hz\tRUNNING\n"
       "3\talsa_input.usb-Generic_Mic.mono-fallback\tm\ts16le 1ch 48000Hz\tIDLE\n")
m = sentry.parse_sources(out)
assert m == {"alsa_input.usb-Andrea-00.analog-stereo": 2,
             "alsa_input.usb-Generic_Mic.mono-fallback": 1}, m
assert sentry.pick_source(m, "").startswith("alsa_input.usb-Andrea")
assert sentry.pick_source(m, "generic").endswith("mono-fallback")
assert sentry.pick_source(m, "nothing").startswith("alsa_input.usb-Andrea")
assert sentry.pick_source({}, "x") is None and sentry.parse_sources("") == {}
# -- several microphones
import io as io_mod  # noqa: E402
import microphones as mics_mod  # noqa: E402

one = mics_mod.mic_list({"device": "andrea", "microphone_volume": 27, "gain_db": 99})
assert one == [{"id": "main", "name": "", "device": "andrea", "volume": 27, "gain_db": 40,
                "cameras": None, "listed": False, "first": True}], one
assert mics_mod.mic_list({})[0]["device"] == "" and mics_mod.mic_list({"microphones": []})[0]["id"] == "main"
many = mics_mod.mic_list({"device": "ignored", "microphones": [
    {"name": "Back Yard", "device": "Andrea", "cameras": ["camera.Yard", " "]},
    {"name": "back-yard", "device": "x"},                 # the same id again: skipped
    {"name": "  "}, "nonsense", {"name": "main"},          # named by its place; not an entry; the reserved id
    {"name": "Nursery", "device": "generic", "volume": 300, "gain_db": "12", "cameras": []}]})
assert [(x["id"], x["name"], x["device"], x["first"], x["listed"]) for x in many] == [
    ("back_yard", "Back Yard", "Andrea", True, True), ("microphone_3", "Microphone 3", "", False, True),
    ("nursery", "Nursery", "generic", False, True)], many
assert many[0]["cameras"] == ["camera.yard"] and many[2]["cameras"] is None
assert many[2]["volume"] == 150 and many[2]["gain_db"] == 12 and many[0]["volume"] == 0
many = [many[0], many[2]]            # the two named ones, for the tests below
# the volume and the gain are for every microphone; a row's own replace them; a row needs no name
both = mics_mod.mic_list({"microphone_volume": 60, "gain_db": 6, "microphones": [
    {"device": "usb-Andrea"}, {"name": "Nursery", "volume": 90, "gain_db": 0}]})
assert [(x["name"], x["device"], x["volume"], x["gain_db"]) for x in both] == [
    ("usb-Andrea", "usb-Andrea", 60, 6), ("Nursery", "", 90, 6)], both
# no list: every microphone found. One is the plain "main"; several are named by their devices
A, G = "alsa_input.usb-Andrea_Comm_USB-SA-00.analog-stereo", "alsa_input.usb-Generic_USB_Audio-00.mono-fallback"
assert mics_mod.short_name(A) == "Andrea Comm USB-SA" and mics_mod.short_name("") == "Microphone"
assert mics_mod.mic_list({"microphone_volume": 60}, [A]) == [
    {"id": "main", "name": "", "device": "", "volume": 60, "gain_db": 0, "cameras": None, "listed": False, "first": True}]
found = mics_mod.mic_list({"microphone_volume": 60}, [A, G, G])
assert [(x["id"], x["name"], x["device"], x["volume"], x["first"], x["listed"]) for x in found] == [
    ("andrea_comm_usb_sa", "Andrea Comm USB-SA", A, 60, True, True),
    ("generic_usb_audio", "Generic USB Audio", G, 60, False, True),
    ("generic_usb_audio_3", "Generic USB Audio 3", G, 60, False, True)], found
assert mics_mod.mic_list({"microphones": [{"name": "Yard"}]}, [A, G])[0]["id"] == "yard"       # a list wins
assert mics_mod.slug("  Salon / Front-Door #2 ") == "salon_front_door_2" and mics_mod.slug("!!") == ""
# a listed microphone takes only a free source that matches it
claims = mics_mod.Claims()
assert claims.take("back_yard", m, "andrea").startswith("alsa_input.usb-Andrea")
assert claims.take("nursery", m, "andrea") is None                       # taken by the other one
assert claims.take("nursery", m, "").endswith("mono-fallback")           # any FREE one
assert claims.take("third", m, "") is None and claims.take("third", m, "nothing") is None
assert claims.take("back_yard", m, "andrea").startswith("alsa_input.usb-Andrea")   # its own, again
claims.release("back_yard")
assert claims.take("third", m, "").startswith("alsa_input.usb-Andrea") and claims.take("x", {}, "") is None
# two microphones never share an event name; one keeps its own
stamps = mics_mod.Stamps()
assert stamps.take("a", "20260301-235959", sentry.next_stamp) == "20260301-235959"
assert stamps.take("a", "20260301-235959", sentry.next_stamp) == "20260301-235959"
assert stamps.take("b", "20260301-235959", sentry.next_stamp) == "20260302-000000"
assert stamps.take("c", "20260301-235959", sentry.next_stamp) == "20260302-000001"
# the Record button: once for each microphone
asked = mics_mod.Requests()
asked.ask(["a", "b"])
assert asked.take("a") and not asked.take("a") and asked.waiting() == {"b"} and not asked.take("c")
# the recorder: exactly the frames asked for, an error when it ends
started = []


class FakeProc:
    def __init__(self, args, **kw):
        started.append(args)
        self.stdout = io_mod.BytesIO(b"\x01\x02\x03\x04" * 5)
        self.killed = False

    def kill(self):
        self.killed = True

    def wait(self, timeout=None):
        return 0


rec = mics_mod.Recorder("alsa_input.usb-X", 44100, 2, popen=FakeProc)
assert started[0][:2] == ["parec", "--device=alsa_input.usb-X"] and "--rate=44100" in started[0]
assert "--channels=2" in started[0] and "--format=s16le" in started[0]
assert rec.read(3, exception_on_overflow=False) == b"\x01\x02\x03\x04" * 3
try:
    rec.read(3)                                    # only 2 frames are left: the recorder ended
    raise AssertionError("a short read must be an error")
except OSError:
    pass
rec.close()
assert rec.proc.killed
# sensors: three per listed microphone, none for the single one; the ones that left are removed
disc = mics_mod.mic_discovery(many, "sound_sentry")
assert len(disc) == 6 and mics_mod.mic_discovery(one, "sound_sentry") == {}
lvl = disc["sensor/sound_sentry/mic_nursery_level/config"]
assert lvl["state_topic"] == "sound_sentry/mic/nursery/level" and lvl["name"] == "Nursery input level"
assert lvl["unique_id"] == "sound_sentry_mic_nursery_level"
assert mics_mod.gone_topics(["nursery", "garage"], many) == [
    "sensor/sound_sentry/mic_garage_microphone/config", "sensor/sound_sentry/mic_garage_level/config",
    "sensor/sound_sentry/mic_garage_probability/config"]
assert mics_mod.gone_topics(["garage"], one)[0].endswith("mic_garage_microphone/config")
# the page's rows
state = sentry.State()
state.mic(many[0], "microphone", "src-a")
state.mic(many[1], "level", "-20")
assert state.add_prob(many[0], 0.2) == 0.2 and state.add_prob(many[0], 0.9) == 0.9
assert state.add_prob(many[1], 0.4) == 0.4 and state.probs == [0.2, 0.9]          # the first one's
rows = state.mic_rows()
assert [(r["id"], r["name"], r["microphone"], r["level"], r["bark_probability"]) for r in rows] == [
    ("back_yard", "Back Yard", "src-a", None, 0.9), ("nursery", "Nursery", None, "-20", 0.4)], rows
print("microphones ok")

# -- how loud the microphone is
PACTL = """Source #0
\tState: SUSPENDED
\tName: alsa_output.x.monitor
\tMute: no
\tVolume: front-left: 65536 / 100% / 0.00 dB,   front-right: 65536 / 100% / 0.00 dB
Source #1
\tState: RUNNING
\tName: alsa_input.usb-Example_Mic-00.analog-stereo
\tMute: no
\tVolume: front-left: 19661 /  30% / -31.37 dB,   front-right: 19661 /  30% / -31.37 dB
Source #2
\tName: alsa_input.usb-Other-00.mono
\tMute: yes
\tVolume: mono: 65536 / 100% / 0.00 dB
"""
assert sentry.parse_volume(PACTL, "alsa_input.usb-Example_Mic-00.analog-stereo") == "30%"
assert sentry.parse_volume(PACTL, "alsa_input.usb-Other-00.mono") == "muted"
assert sentry.parse_volume(PACTL, "alsa_output.x.monitor") == "100%"
assert sentry.parse_volume(PACTL, "no.such.source") is None and sentry.parse_volume("", "x") is None
assert sentry.suggested_gain(-36) == 30 and sentry.suggested_gain(-3) == 0 and sentry.suggested_gain(-80) == 40
print("volume ok")

# -- the second opinion (YAMNet)
import numpy as np  # noqa: E402  (the real one: this part needs it)
import second_opinion as so  # noqa: E402

assert so.verdict(0.41, 0.01, "Bow-wow") == "bark" and so.verdict(0.02, 0.30, "Speech") == "baby_cry"
assert so.verdict(0.01, 0.02, "Speech") == "Speech" and so.verdict(0.0, 0.0, None) == "unclear"
assert so.verdict(0.05, 0.05, None) == "bark"
assert len(so.windows(np.zeros(100))) == 1 and so.windows(np.zeros(100))[0].size == so.WINDOW
three = so.windows(np.ones(48000))
assert all(w.size == so.WINDOW for w in three) and len(three) == 6, len(three)
assert so.level_db(np.array([0.5, -1.0])) == 0.0 and so.level_db(np.array([0.0158])) == -36.0
assert so.level_db(np.array([])) == -120.0
names = ["Speech", "Dog", "Bark", "Baby cry, infant cry", "Silence", "Music", "Animal"]
got = so.summarise(np.array([0.10, 0.41, 0.33, 0.01, 0.90, 0.20, 0.50]), names)
assert got["dog"] == 0.41 and got["baby_cry"] == 0.01 and got["verdict"] == "bark", got
assert [t[0] for t in got["top"]] == ["Dog", "Bark", "Music"], got       # Silence and Animal say nothing
got = so.summarise(np.array([0.60, 0.0, 0.0, 0.0, 0.2, 0.1, 0.0]), names)
assert got["verdict"] == "Speech", got
missing = so.Judge(pathlib.Path("no-such-model.tflite"))
assert missing.available is False and missing.why and missing.judge(np.zeros(16000)) is None
model = pathlib.Path(sys.argv[1]) / "models" / "yamnet.tflite"
judge = so.Judge(model)
if judge.available:
    import wave as wave_mod
    with wave_mod.open(str(pathlib.Path(sys.argv[1]) / "selftest" / "dev.wav")) as wf:
        raw = np.frombuffer(wf.readframes(wf.getnframes()), dtype=np.int16)
        sound = raw.reshape(-1, wf.getnchannels()).mean(axis=1) / 32768.0
    # 44.1 kHz -> 16 kHz, roughly (the App itself uses torchaudio's resampler)
    smooth = np.convolve(sound, np.ones(3) / 3, mode="same")
    at = np.arange(0, int(len(smooth) * 16000 / 44100)) * 44100 / 16000
    sound = np.interp(at, np.arange(len(smooth)), smooth).astype(np.float32)
    loud = judge.judge(sound[:3 * 16000])                     # the sample starts with barks
    assert loud["verdict"] == "bark" and loud["dog"] >= 0.2 and loud["ms"] > 0, loud
    quiet = judge.judge(sound[:3 * 16000] * 0.015)            # the same, 36 dB quieter
    assert quiet["verdict"] == "bark" and quiet["level_db"] < -30, quiet   # judged on its own level
    best, numbers = judge.look(sound[:3 * 16000])
    assert numbers.shape == (len(so.windows(sound[:3 * 16000])), judge.width) and judge.width in (1024, 521)
    assert judge.width == 1024, "this runtime should let the inner layer be read"
    assert float(np.abs(numbers[0] - numbers[-1]).max()) > 0                # they follow the sound
    scores = judge.classify(sound[:3 * 16000])
    assert np.allclose(best, scores)
    assert scores.shape == (521,) and judge.index["Dog"] == 69 and float(scores[judge.index["Dog"]]) >= 0.2
    silent = judge.judge(np.zeros(3 * 16000, dtype=np.float32))
    assert silent["dog"] < 0.05 and silent["baby_cry"] < 0.05, silent
    print("second opinion ok (real YAMNet):", loud["top"][0], f"{loud['ms']} ms")
else:
    print("second opinion: no LiteRT here, only the arithmetic was checked -", judge.why)

# -- the catalog sounds: when is one "heard"
import detectors as det_mod  # noqa: E402

IDX = {"Speech": 0, "Baby cry, infant cry": 1, "Doorbell": 2}
CRY = {"id": "baby_cry", "name": "Baby crying", "source": "general", "enabled": True,
       "classes": ["Baby cry, infant cry", "Not in the model"], "threshold": 0.3}
BELL = {"id": "doorbell", "name": "Doorbell", "source": "general", "enabled": True,
        "classes": ["Doorbell"], "threshold": 0.5}
OFF = {**BELL, "id": "off_one", "enabled": False}
OWN = {"id": "my_sound", "name": "Mine", "source": "trained", "enabled": True, "classes": []}
BARK = {"id": "bark", "name": "Dog bark", "source": "original", "enabled": True, "classes": ["Dog"]}
assert [x["id"] for x in det_mod.listening([BARK, CRY, BELL, OFF, OWN])] == ["baby_cry", "doorbell"]
assert det_mod.sound_score(CRY, [0.9, 0.4, 0.1], IDX) == 0.4 and det_mod.sound_score(OWN, [0.9, 0.4, 0.1], IDX) == 0.0
assert det_mod.worth_asking(-30, -47) and not det_mod.worth_asking(-40, -47)       # 10 dB over the room
assert not det_mod.worth_asking(-30, None) and not det_mod.worth_asking(-60, -80)   # no level yet; too faint
w = det_mod.Watch()
both = [CRY, BELL]
assert w.update(both, [0.0, 0.4, 0.6], IDX, 100.0) == []                            # one look is not enough
fired = w.update(both, [0.0, 0.5, 0.2], IDX, 100.5)                                 # cry: 2 of 3; bell: 1
assert [(x["id"], sc) for x, sc in fired] == [("baby_cry", 0.5)]
assert [x["id"] for x, _ in w.update(both, [0.0, 0.9, 0.9], IDX, 101.0)] == ["doorbell"]   # bell: 2 of 3
assert w.update(both, [0.0, 0.9, 0.9], IDX, 101.5) == []                            # both in their quiet time
assert w.update(both, [0.0, 0.9, 0.0], IDX, 102.0) == []                            # the cry is in its quiet time
w.miss(both)
w.miss(both)                                                                        # two silent looks: forgotten
assert w.update(both, [0.0, 0.9, 0.0], IDX, 111.0) == []
assert [x["id"] for x, _ in w.update(both, [0.0, 0.9, 0.0], IDX, 111.5)] == ["baby_cry"]   # quiet time over
disc = det_mod.sound_discovery([BARK, CRY, OFF, OWN], "sound_sentry")
assert disc["binary_sensor/sound_sentry/sound_baby_cry/config"]["state_topic"] == "sound_sentry/sound/baby_cry"
assert disc["binary_sensor/sound_sentry/sound_baby_cry/config"]["unique_id"] == "sound_sentry_sound_baby_cry"
assert disc["binary_sensor/sound_sentry/sound_off_one/config"] is None                # off: its sensor goes
assert disc["binary_sensor/sound_sentry/sound_my_sound/config"] is None and len(disc) == 3   # the bark has its own
assert det_mod.event_types([BARK, CRY, BELL, OFF, OWN]) == ["bark", "baby_cry", "doorbell"]
print("detectors ok")

# -- a learned sound is listened for like a catalog one
assert det_mod.listening([OWN]) == [] and det_mod.listening([OWN], {"my_sound"}) == [OWN]
assert det_mod.listening([{**OWN, "enabled": False}], {"my_sound"}) == []
assert det_mod.sound_score(OWN, [0.9, 0.4, 0.1], IDX, {"my_sound": 0.8}) == 0.8
assert det_mod.threshold_of(OWN) == 0.5 and det_mod.threshold_of({**OWN, "threshold": 0.8}) == 0.8
assert det_mod.threshold_of(CRY) == 0.3
w2 = det_mod.Watch()
assert w2.update([OWN], [0, 0, 0], IDX, 1.0, {"my_sound": 0.45}) == []          # under half: not it
assert w2.update([OWN], [0, 0, 0], IDX, 1.5, {"my_sound": 0.9}) == []
assert [x["id"] for x, _ in w2.update([OWN], [0, 0, 0], IDX, 2.0, {"my_sound": 0.7})] == ["my_sound"]
disc2 = det_mod.sound_discovery([OWN], "sound_sentry", {"my_sound"})
assert disc2["binary_sensor/sound_sentry/sound_my_sound/config"]["name"] == "Mine"
assert det_mod.event_types([BARK, CRY, OWN], {"my_sound"}) == ["bark", "baby_cry", "my_sound"]

# -- learning a sound of your own
import training as tr  # noqa: E402

assert tr.region(30.0, 15.0) == (12.0, 16.0) and tr.region(30.0, None) == (0.0, 30.0)
assert tr.region(30.0, 0.5) == (0.0, 1.5) and tr.region(2.0, 99.0) == (0.0, 2.0)
assert tr.region(10.0, 10.4) == (7.4, 10.0)                                  # noted just past the end
assert tr.loudest([np.zeros(4), np.ones(4), np.ones(4) * 3, np.ones(4) * 2, np.ones(4) * 0.5], 3) == [1, 2, 3]
assert tr.loudest([np.zeros(4)], 3) == [] and tr.loudest([], 3) == []
rng = np.random.default_rng(7)
centre_a, centre_b = rng.standard_normal(64) * 2, rng.standard_normal(64) * 2


def clips(centre, n, name, spread=1.0):
    return {f"{name}{i}": centre + rng.standard_normal((3, 64)) * spread for i in range(n)}


yes, no = clips(centre_a, 10, "a"), clips(centre_b, 12, "b")
examples = {**{c: ("my_sound", v) for c, v in yes.items()}, **{c: ("other", v) for c, v in no.items()}}
got = tr.learn(examples, "my_sound")
assert got["state"] == "ready" and got["accuracy"] >= 0.9 and got["positives"] == 10 and got["negatives"] == 12, got
assert float(tr.score(got["head"], centre_a)[0]) > 0.9 and float(tr.score(got["head"], centre_b)[0]) < 0.1
few = tr.learn({c: examples[c] for c in list(yes)[:7] + list(no)}, "my_sound")
assert few["state"] == "collecting" and few["head"] is None and few["positives"] == 7
same = {**{f"a{i}": ("my_sound", rng.standard_normal((3, 64))) for i in range(10)},
        **{f"b{i}": ("bark", rng.standard_normal((3, 64))) for i in range(10)}}
mixed = tr.learn(same, "my_sound")                              # nothing tells the two apart
assert mixed["state"] == "weak" and mixed["accuracy"] < tr.GOOD_ENOUGH and mixed["head"] is not None, mixed
# a head is kept on disk and comes back the same
folder = pathlib.Path(tempfile.mkdtemp())
tr.save_head(folder / "my_sound.npz", got["head"], {"state": "ready", "accuracy": got["accuracy"]})
head, facts = tr.load_head(folder / "my_sound.npz")
assert facts == {"state": "ready", "accuracy": got["accuracy"]}
assert np.allclose(tr.score(head, centre_a), tr.score(got["head"], centre_a))
(folder / "broken.npz").write_bytes(b"not a model")
assert tr.load_head(folder / "broken.npz") is None and tr.load_head(folder / "none.npz") is None
# the trainer: learns in the background, tells how each sound stands, scores live sound
labels_now = {c: label for c, (label, _v) in examples.items()}
asked, told = [], []
trainer = tr.Trainer(folder, lambda: dict(labels_now), lambda clip: (asked.append(clip), examples[clip][1])[1],
                     lambda: ["my_sound", "new_one"], changed=lambda: told.append(1), log=lambda text: None)
assert trainer.ready() == {"my_sound"}                           # the head saved above is in use at once
assert trainer.status()["my_sound"]["positives"] == 10 and trainer.status()["new_one"]["state"] == "collecting"
assert trainer.learn_all() == {"my_sound": "ready", "new_one": "collecting"} and told == [1]
assert len(asked) == 22 and trainer.scores(centre_a)["my_sound"] > 0.9 and "new_one" not in trainer.scores(centre_a)
trainer.learn_all()
assert len(asked) == 22                                          # clips are read once
assert trainer.scores(np.zeros(5)) == {}                         # numbers of another width: no answer
st = trainer.status()["my_sound"]
assert st["state"] == "ready" and st["negatives"] == 12 and st["needed"] == 8 and st["learning"] is False
# which learned sound a clip is most like: the best of its seconds
not_it = next(c for c, label in labels_now.items() if label != "my_sound")
assert trainer.like(next(iter(yes)))["my_sound"] > 0.9 and trainer.like(not_it)["my_sound"] < 0.5
assert trainer.like("no such clip") == {} and "new_one" not in trainer.like(not_it)
for clip in list(yes)[:5]:
    del labels_now[clip]                                          # labels taken back: too few now
# ... a sound that was learned stays learned: the head that passed is used, and kept on disk
assert trainer.learn_all()["my_sound"] == "ready" and trainer.ready() == {"my_sound"}
st = trainer.status()["my_sound"]
assert st["state"] == "ready" and st["attempt"]["state"] == "collecting" and st["positives"] == 5, st
assert trainer.scores(centre_a)["my_sound"] > 0.9
again = tr.Trainer(folder, lambda: dict(labels_now), lambda clip: examples[clip][1],
                   lambda: ["my_sound"], log=lambda text: None)
assert again.ready() == {"my_sound"} and again.status()["my_sound"]["attempt"]["state"] == "collecting"
for clip in list(yes)[:5]:
    labels_now[clip] = "my_sound"
assert trainer.learn_all()["my_sound"] == "ready" and "attempt" not in trainer.status()["my_sound"]
trainer.request(now=True)
time.sleep(0.5)
assert trainer.status()["my_sound"]["learning"] is False
trainer.forget("my_sound")
# learning from corrections: events of a sound that were labelled as something else
rng2 = np.random.default_rng(7)
real_c, wrong_c = rng2.normal(0, 1, 5) + 4, rng2.normal(0, 1, 5) - 4
corr = {f"r{i}": ("bark", real_c + rng2.normal(0, 0.3, (3, 5))) for i in range(10)}
corr.update({f"w{i}": ("speech", wrong_c + rng2.normal(0, 0.3, (3, 5))) for i in range(10)})
corr.update({f"o{i}": ("speech", rng2.normal(0, 0.3, (3, 5))) for i in range(4)})   # not bark events
kinds_c = {c: ("near" if c.startswith("o") else "bark") for c in corr}
few = {c: v for c, v in corr.items() if c in ("r0", "r1", "w0", "w1")}
got = tr.learn_correction(few, kinds_c, "bark")
assert got["state"] == "collecting" and got["head"] is None and (got["right"], got["wrong"]) == (2, 2)
got = tr.learn_correction(corr, kinds_c, "bark")
assert got["state"] == "ready" and (got["right"], got["wrong"]) == (10, 10), got   # the "near" clips are not its events
assert got["lost"] == 0 and got["caught"] >= 0.9
assert tr.score(got["head"], wrong_c)[0] > tr.SURE and tr.score(got["head"], real_c)[0] < 0.2
# clips that cannot be told apart: it learns, fails its own check, and decides nothing
mixed = {f"m{i}": ("bark" if i % 2 else "speech", rng2.normal(0, 1, (3, 5))) for i in range(24)}
got = tr.learn_correction(mixed, {c: "bark" for c in mixed}, "bark")
assert got["state"] == "weak" and got["head"] is not None, got
labels_c = {c: label for c, (label, _v) in corr.items()}
doubter = tr.Trainer(folder / "c", lambda: dict(labels_c), lambda clip: corr[clip][1], lambda: [],
                     log=lambda text: None, kinds=lambda: dict(kinds_c), corrected=lambda: ["bark", "door"])
assert doubter.doubting() == set() and doubter.doubts(wrong_c) == {}
assert doubter.corrections()["bark"]["state"] == "collecting" and doubter.corrections()["bark"]["wrong"] == 10
doubter.learn_all()
assert doubter.doubting() == {"bark"} and doubter.doubts(wrong_c)["bark"] > tr.SURE > doubter.doubts(real_c)["bark"]
assert doubter.corrections()["door"] == {"state": "collecting", "lost": None, "caught": None, "right": 0,
                                         "wrong": 0, "needed": 8, "sure": tr.SURE}
assert doubter.doubts(np.zeros(7)) == {}
# it is in use at once after a restart, and goes when the labels no longer support it
assert tr.Trainer(folder / "c", lambda: dict(labels_c), lambda clip: corr[clip][1], lambda: [], log=lambda text: None,
                  kinds=lambda: dict(kinds_c), corrected=lambda: ["bark"]).doubting() == {"bark"}
for clip in [c for c in labels_c if c.startswith("w")][:5]:
    del labels_c[clip]
doubter.learn_all()
assert doubter.doubting() == set() and not (folder / "c" / "not_bark.npz").exists()
# switched off: nothing is learned from corrections
off = tr.Trainer(folder / "c2", lambda: {c: lab_c for c, (lab_c, _v) in corr.items()}, lambda clip: corr[clip][1], lambda: [],
                 log=lambda text: None)
off.learn_all()
assert off.doubting() == set() and off.corrections() == {}
assert not (folder / "my_sound.npz").exists() and trainer.ready() == set()
# the pieces of a clip that are learned from
sound_clip = np.zeros(30 * 16000, dtype=np.float32)
sound_clip[int(13.2 * 16000):int(14.6 * 16000)] = 0.5             # the sound, just before second 15
pieces = sentry.clip_pieces(sound_clip, 15.0)
assert len(pieces) == 3 and all(len(x) == so.WINDOW and float(np.abs(x).max()) == 0.5 for x in pieces)
assert sentry.clip_pieces(np.zeros(8000, dtype=np.float32), None) == []
assert len(sentry.clip_pieces(np.ones(16000, dtype=np.float32), None)) == 1
if judge.available:
    # real sound through the real model: a steady tone against bursts of noise
    def tone(seed):
        r = np.random.default_rng(seed)
        t_ = np.arange(so.WINDOW) / 16000
        return (0.3 * np.sin(2 * np.pi * (700 + 40 * r.standard_normal()) * t_)
                + 0.01 * r.standard_normal(so.WINDOW)).astype(np.float32)

    def bursts(seed):
        r = np.random.default_rng(seed)
        out = 0.01 * r.standard_normal(so.WINDOW)
        for start in r.integers(0, so.WINDOW - 2000, 4):
            out[start:start + 1500] += 0.4 * r.standard_normal(1500)
        return out.astype(np.float32)

    real = {**{f"t{i}": ("beep", judge.look(tone(i))[1]) for i in range(9)},
            **{f"n{i}": ("other", judge.look(bursts(100 + i))[1]) for i in range(9)}}
    learned_real = tr.learn(real, "beep")
    assert learned_real["state"] == "ready", learned_real
    assert float(tr.score(learned_real["head"], judge.look(tone(50))[1][0])[0]) > 0.5
    assert float(tr.score(learned_real["head"], judge.look(bursts(150))[1][0])[0]) < 0.5
print("learning ok")

# -- detection settings
d = sentry.detection_settings({})
assert d == {"threshold": 0.88, "confirm_windows": 5, "confirm_hits": 3, "barking_seconds": 10,
             "min_seconds_between_events": 1, "max_events_per_minute": 4}, d
d = sentry.detection_settings({"threshold": "0.7", "confirm_hits": 9, "confirm_windows": 4,
                             "barking_seconds": 0, "max_events_per_minute": "x"})
assert d["threshold"] == 0.7 and d["confirm_hits"] == 4 and d["confirm_windows"] == 4
assert d["barking_seconds"] == 1 and d["max_events_per_minute"] == 4
assert sentry.page_languages({}) == ["en"] and sentry.page_languages({"languages": []}) == ["en"]
assert sentry.page_languages({"languages": ["HE", "en", "he", "xx", 5]}) == ["he", "en"]
assert sentry.page_languages({"languages": ["ru"]}) == ["ru"] and sentry.page_languages({"languages": ["zz"]}) == ["en"]
# -- a bark the model almost confirmed
import detectors as det_mod
nm = det_mod.NearMiss(0.88)
assert nm.level == 0.6 and det_mod.NearMiss(0.5).level == 0.34
nm.heard(0.59, 100.0)
assert nm.due(102.0, 0.0, False) is None                      # never got near
nm.heard(0.7, 100.0); nm.heard(0.81, 100.2); nm.heard(0.1, 100.5)
assert nm.due(100.9, 0.0, False) is None                      # a confirmation may still come
assert nm.due(101.0, 0.0, False) == 0.81 and nm.due(102.0, 0.0, False) is None    # once
nm.heard(0.9, 110.0)
assert nm.due(111.5, 0.0, False) is None                      # under a minute after the last
nm.heard(0.9, 200.0); nm.confirmed()
assert nm.due(201.5, 0.0, False) is None                      # it became a bark
nm.heard(0.9, 300.0)
assert nm.due(301.5, 300.4, False) is None                    # another sound's event took it
nm.heard(0.9, 400.0)
assert nm.due(401.5, 0.0, True) is None                       # a clip was being collected
nm.heard(0.75, 500.0)
assert nm.due(501.5, 300.4, False) == 0.75
assert sounds_mod.Sounds(folder / "near.json", CATALOG).add("near")[0] is None      # a reserved word
# -- a bypassed sound: no sensor, no event type; a field of the sound; an event apart
DOOR = {"id": "door", "name": "Door", "source": "general", "enabled": True, "classes": ["Glass"], "ignore": True}
assert det_mod.listening([DOOR]) == [DOOR]                    # still listened for
assert list(det_mod.sound_discovery([DOOR], "sound_sentry").values()) == [None]
assert det_mod.event_types([DOOR]) == ["bark"]
# a bark is dropped only when its own second is the bypassed sound
assert 0 < det_mod.BYPASS_WAIT < 1
GLASS, OWN = {"Glass": 0, "Dog": 1}, {"id": "s_door", "source": "trained", "enabled": True, "ignore": True}
assert det_mod.same_sound([DOOR], [0.1, 0.9], GLASS) is None            # a dog, not the door
assert det_mod.same_sound([DOOR], [0.6, 0.9], GLASS) == (DOOR, 0.6)
assert det_mod.same_sound([dict(DOOR, ignore=False)], [0.6, 0.9], GLASS) is None   # not bypassed
assert det_mod.same_sound([DOOR, OWN], [0.6, 0.0], GLASS, {"s_door": 0.4}) == (DOOR, 0.6)   # under a half: not sure
assert det_mod.same_sound([DOOR, OWN], [0.6, 0.0], GLASS, {"s_door": 0.97}) == (OWN, 0.97)
assert det_mod.same_sound([], [0.6, 0.9], GLASS) is None
# -- thunder is no bark
TIX = {"Dog": 0, "Bark": 1, "Thunder": 2, "Thunderstorm": 3, "Explosion": 4, "Speech": 5}
assert det_mod.not_a_dog([0.0, 0.0, 0.45, 0.3, 0.0, 0.0], TIX) == ("Thunder", 0.45)
assert det_mod.not_a_dog([0.6, 0.4, 0.45, 0.0, 0.0, 0.0], TIX) is None          # a dog in a storm
assert det_mod.not_a_dog([0.0, 0.0, 0.1, 0.05, 0.0, 0.9], TIX) is None          # too unsure; speech is not thunder
assert det_mod.not_a_dog([0.0, 0.0, 0.0, 0.0, 0.35, 0.0], TIX) == ("Explosion", 0.35)
assert det_mod.not_a_dog([0.0, 0.0, 0.3, 0.0, 0.0, 0.0], {"Speech": 5}) is None  # classes missing
assert sentry.load_options()["reject_thunder"] is True
# -- talk and music are no bark
VIX = {"Dog": 0, "Speech": 1, "Music": 2, "Television": 3}
assert det_mod.voices([0.0, 0.5, 0.1, 0.0], VIX) == ("Speech", 0.5)
assert det_mod.voices([0.0, 0.1, 0.4, 0.0], VIX) == ("Music", 0.4)
assert det_mod.voices([0.0, 0.33, 0.26, 0.0], VIX) is None       # as loud as real barks got
assert det_mod.voices([0.25, 0.9, 0.9, 0.0], VIX) is None        # the model hears a dog too
assert det_mod.voices([0.0, 0.45, 0.6, 0.0], VIX) == ("Music", 0.6)   # the surer of the two
assert det_mod.voices([0.0, 0.0, 0.0, 0.35], VIX) == ("Television", 0.35)
assert sentry.load_options()["reject_voices"] is True
# a bypassed event in which a real bark was heard after all becomes the bark's event
turned = folder / "turned"
sentry.note_event(turned, "e1", 0.9, None, 3.0, kind="door", bypassed="door")
meta = sentry.note_event(turned, "e1", 0.7, 45, 4.5, bypassed=None)
assert meta["kind"] == "bark" and "bypassed" not in meta and meta["probability"] == 0.7, meta
assert meta["barks"] == 1 and meta["audio_bark_at"] == 4.5 and meta["direction"] == 45
assert sentry.note_event(turned, "e1", 0.8, None, 5.0, bypassed=None)["barks"] == 2
byp = sounds_mod.Sounds(folder / "bypass.json", CATALOG)
assert byp.get("bark")["ignore"] is False and byp.update("bark", {"ignore": True})[0]["ignore"] is False
assert byp.update("baby_cry", {"ignore": True})[0]["ignore"] is True
assert sounds_mod.Sounds(folder / "bypass.json", CATALOG).get("baby_cry")["ignore"] is True
bf = pathlib.Path(tempfile.mkdtemp())
assert sentry.note_event(bf, "20260103-100000", 0.6, None, 14.0, kind="door", bypassed="door")["bypassed"] == "door"
assert sentry.note_event(bf, "20260103-100000", 0.7, None)["bypassed"] == "door"          # left as it is
(bf / "20260103-100000.wav").write_bytes(b"x")
assert sentry.list_events(bf)[0]["bypassed"] == "door" and sentry.list_events(bf)[0]["kind"] == "door"
assert "bypassed" not in sentry.note_event(bf, "20260103-100000", 0.9, 10, bypassed=None)  # a real bark after all
assert sentry.list_events(bf)[0]["bypassed"] is None
# the day's count of unexplained clips survives a restart
count_file = folder / "count" / "today.json"
day = det_mod.DayCount(count_file)
assert [day.take(2, "2026-01-01") for _ in range(3)] == [True, True, False]
assert det_mod.DayCount(count_file).take(2, "2026-01-01") is False          # after a restart: still full
assert det_mod.DayCount(count_file).take(3, "2026-01-01") is True
assert det_mod.DayCount(count_file).take(1, "2026-01-02") is True           # a new day
count_file.write_text("not json")
assert det_mod.DayCount(count_file).take(1, "2026-01-02") is True and day.take(0, "2026-01-03") is False
print("settings ok")

# -- events: names, grouping, metadata, pruning
folder = pathlib.Path(tempfile.mkdtemp())
for ev in ("20260101-100000", "20260101-110000", "20260102-090000"):
    (folder / f"{ev}.wav").write_bytes(b"RIFF" + b"0" * 96)
(folder / "20260101-110000_yard_cam_3_110001.jpg").write_bytes(b"jpg")
(folder / "20260101-110000_gate_cam_110001.jpg").write_bytes(b"jpg")
(folder / "20260101-110000_yard_cam_3_110020.jpg").write_bytes(b"jpg")
(folder / "20260101-110000_yard_cam_3_110001.mp4").write_bytes(b"0123456789")
(folder / "notes.txt").write_text("not an event")
(folder / "20260101-110000_../evil_110001.jpg".replace("/", "_")).write_bytes(b"x")
meta = sentry.note_event(folder, "20260101-110000", 0.9, 90, 15.0)
assert abs(meta.pop("bark_epoch") - time.time()) < 5
assert meta == {"barks": 1, "probability": 0.9, "direction": 90, "audio_bark_at": 15.0, "kind": "bark"}, meta
assert sentry.note_event(folder, "20260101-100000", 0.0, None, 12.0, kind="manual")["kind"] == "manual"
meta = sentry.note_event(folder, "20260101-110000", 0.95, 80)
meta = sentry.note_event(folder, "20260101-110000", 0.89, 10)
assert meta["barks"] == 3 and meta["probability"] == 0.95 and meta["direction"] == 80
assert meta["audio_bark_at"] == 15.0
evs = sentry.list_events(folder)
assert [e["id"] for e in evs] == ["20260102-090000", "20260101-110000", "20260101-100000"]
mid = evs[1]
assert mid["audio"] == "20260101-110000.wav" and mid["barks"] == 3 and mid["direction"] == 80
assert [(p["camera"], p["at"]) for p in mid["pictures"]] == [
    ("gate_cam", "110001"), ("yard_cam_3", "110001"), ("yard_cam_3", "110020")], mid["pictures"]
assert [v["file"] for v in mid["videos"]] == ["20260101-110000_yard_cam_3_110001.mp4"]
assert evs[0]["pictures"] == [] and evs[0]["probability"] is None
assert not sentry.EVENT_RE.match("../etc/passwd") and not sentry.EVENT_RE.match("20260101-110000_a/b_110001.jpg")
assert sentry.prune_events(folder, 0) == 0
assert sentry.prune_events(folder, 2) == 1
left = sorted(f.name for f in folder.iterdir())
assert "20260101-100000.wav" not in left and "notes.txt" in left
assert "20260101-110000_gate_cam_110001.jpg" in left and "20260102-090000.wav" in left
assert sentry.list_events(pathlib.Path("/no/such/folder")) == []
print("events ok")

# -- the microphone's sound in the videos
assert sentry.parse_duration("  Duration: 00:00:20.03, start: 0.000000, bitrate") == 20.03
assert sentry.parse_duration("Duration: 01:02:03.5,") == 3723.5
assert sentry.parse_duration("no such line") is None and sentry.parse_duration(None) is None
# bark at t=1000, 15 s into the clip (clip starts at 985); a 20 s video ended at 1022 -> began at 1002
assert sentry.sound_offset(1000.0, 15.0, 1022.0, 20.0) == 17.0
exe = sentry.ffmpeg_exe()
if exe:
    import subprocess
    import wave
    work = pathlib.Path(tempfile.mkdtemp())
    video, audio = work / "20260101-120000_cam_120001.mp4", work / "20260101-120000.wav"
    subprocess.run([exe, "-y", "-loglevel", "error", "-f", "lavfi", "-i", "testsrc=duration=6:size=160x120:rate=10",
                    "-pix_fmt", "yuv420p", str(video)], check=True)
    with wave.open(str(audio), "wb") as wf:
        wf.setnchannels(2)
        wf.setsampwidth(2)
        wf.setframerate(44100)
        wf.writeframes(b" " * 2 * 44100 * 30)          # 30 s
    assert abs(sentry.video_seconds(exe, video) - 6.0) < 0.3
    assert sentry.wait_for_file(video, 5, step=0.2) and not sentry.wait_for_file(work / "none.mp4", 0.5, step=0.2)
    assert sentry.add_sound(exe, video, audio, 17.0) is True
    info = subprocess.run([exe, "-hide_banner", "-i", str(video)], capture_output=True, text=True).stderr
    assert "Video:" in info and "Audio: aac" in info, info
    assert abs(sentry.parse_duration(info) - 13.0) < 0.5, info   # sound from 17 s to 30 s outlasts the picture
    assert sorted(f.name for f in work.iterdir()) == ["20260101-120000.wav", "20260101-120000_cam_120001.mp4"]
    assert sentry.add_sound(exe, work / "missing.mp4", audio, 0) is False
    print("video sound ok (real ffmpeg)")
else:
    print("video sound: ffmpeg not installed here, only the arithmetic was checked")

# -- labels: what an event really was, kept with its clip
lab = pathlib.Path(tempfile.mkdtemp())
for ev in ("20260201-100000", "20260201-110000", "20260201-120000", "20260201-130000"):
    (lab / f"{ev}.wav").write_bytes(b"RIFF")
    (lab / f"{ev}_gate_cam_100001.jpg").write_bytes(b"jpg")
    (lab / f"{ev}_gate_cam_100001.mp4").write_bytes(b"mp4")
sentry.note_event(lab, "20260201-100000", 0.9, 90, 15.0)
assert sentry.set_label(lab, "20260201-100000", "bark")["label"] == "bark"
assert sentry.set_label(lab, "20260201-110000", "not_bark")["label"] == "other"   # the old name, kept
assert sentry.read_label(lab, "20260201-100000") == "bark" and sentry.read_label(lab, "20260201-120000") is None
assert sentry.set_label(lab, "20260201-100000", "meow") is None          # not a label
assert sentry.set_label(lab, "20260201-130000", "baby_cry")["label"] == "baby_cry"
assert sentry.set_label(lab, "20260201-130000", None) is not None and sentry.read_label(lab, "20260201-130000") is None
assert sentry.set_label(lab, "20260209-999999", "bark") is None          # no such event
assert sentry.set_label(lab, "../20260201-100000", "bark") is None       # not an event name
kept = json_mod = __import__("json").loads((lab / "20260201-100000.json").read_text())
assert kept["probability"] == 0.9 and kept["label"] == "bark" and kept["labelled_at"] > 0
labelled = {e["id"]: e["label"] for e in sentry.list_events(lab)}
assert labelled == {"20260201-130000": None, "20260201-120000": None,
                    "20260201-110000": "other", "20260201-100000": "bark"}, labelled
assert "label" not in sentry.set_label(lab, "20260201-110000", None)     # taken off again
assert sentry.set_label(lab, "20260201-110000", "other")["label"] == "other"
sentry.set_label(lab, "20260201-120000", None)                            # unlabelled, has a JSON now
# an event the corrections judged "not a bark": labelling it bark brings it back; another label keeps it apart
import json as json_c  # noqa: E402,I001
(lab / "20260201-140000.json").write_text(json_c.dumps({"kind": "bark", "bypassed": "not:bark"}))
assert sentry.doubted("not:bark") == "bark" and sentry.doubted("s_1") is None and sentry.doubted(None) is None
assert sentry.set_label(lab, "20260201-140000", "other").get("bypassed") == "not:bark"
assert "bypassed" not in sentry.set_label(lab, "20260201-140000", "bark")
assert sentry.event_kinds(lab)["20260201-140000"] == "bark"
(lab / "20260201-140000.json").unlink()
# keep the newest 1: 130000 stays whole, 120000 (unlabelled) goes, the two labelled keep clip + JSON
assert sentry.prune_events(lab, 1) == 1
left = sorted(f.name for f in lab.iterdir())
assert left == ["20260201-100000.json", "20260201-100000.wav",
                "20260201-110000.json", "20260201-110000.wav",
                "20260201-130000.json", "20260201-130000.wav", "20260201-130000_gate_cam_100001.jpg",
                "20260201-130000_gate_cam_100001.mp4"], left
assert sentry.prune_events(lab, 1) == 0                                   # nothing more to remove
# ... of each label only the newest keep_labelled, and never fewer than ten
many = pathlib.Path(tempfile.mkdtemp())
for n in range(30):
    name = f"20260301-{100000 + n}"
    (many / f"{name}.wav").write_bytes(b"x")
    (many / f"{name}.json").write_text(__import__("json").dumps(
        {"label": None if n >= 28 else "bark" if n % 2 else "other"}))
assert sentry.prune_events(many, 2, 0) == 0 and len(list(many.glob("*.wav"))) == 30
assert sentry.prune_events(many, 2, 12) == 4                               # 14 of each: the 2 oldest of each go
left = sorted(f.stem for f in many.glob("*.wav"))
assert len(left) == 26 and left[0] == "20260301-100004" and len(list(many.glob("*.json"))) == 26
assert sentry.prune_events(many, 2, 3) == 4 and len(list(many.glob("*.wav"))) == 22    # 3 means 10
assert sentry.prune_events(many, 2, 3) == 0
# -- the App's former name: its event files come along
old, new = pathlib.Path(tempfile.mkdtemp()) / "woofalytics", pathlib.Path(tempfile.mkdtemp()) / "sound_sentry"
old.mkdir()
for name in ("20260301-100000.wav", "20260301-100000.json", "20260301-100000_gate_cam_100001.jpg", "notes.txt"):
    (old / name).write_bytes(b"x")
new.mkdir()
(new / "20260301-100000.json").write_bytes(b"kept")                       # never overwritten
assert sentry.move_old_events(old, new) == 2
assert sorted(f.name for f in new.iterdir()) == ["20260301-100000.json", "20260301-100000.wav",
                                                   "20260301-100000_gate_cam_100001.jpg"]
assert (new / "20260301-100000.json").read_bytes() == b"kept" and old.is_dir()   # notes.txt is not ours
assert sentry.move_old_events(pathlib.Path("/no/such/place"), new) == 0
# -- the catalog's names in other languages line up with the catalog
import zipfile as zip_mod  # noqa: E402

models = pathlib.Path(sys.argv[1]) / "models"
with zip_mod.ZipFile(models / "yamnet.tflite") as packed:
    real_catalog = packed.read(packed.namelist()[0]).decode().splitlines()
translated = sentry.catalog_names(models, real_catalog)
assert set(translated) == {"he", "ru"} and all(len(v) == 521 for v in translated.values())
at = real_catalog.index
assert translated["he"][at("Dog")] == "כלב" and translated["ru"][at("Dog")] == "Собака"
assert translated["he"][at("Doorbell")] == "פעמון דלת" and translated["ru"][at("Field recording")] == "Полевая запись"
assert translated["he"][at("Baby cry, infant cry")] == "בכי תינוק" and translated["he"][at("Shofar")] == "שופר"
short = pathlib.Path(tempfile.mkdtemp())
(short / "names_xx.txt").write_text("one\ntwo\n", encoding="utf-8")       # not one per sound: left out
(short / "names_yy.txt").write_text("a\n\nc\n", encoding="utf-8")        # an empty name: left out
(short / "names_zz.txt").write_text("a\nb\nc\n", encoding="utf-8")
assert sentry.catalog_names(short, ["x", "y", "z"]) == {"zz": ["a", "b", "c"]}
assert sentry.catalog_names(short, []) == {}
# -- a sound may be named in any alphabet
assert sounds_mod.slug("Door bell!") == "door_bell" and sounds_mod.slug("2 beeps") == "s_2_beeps"
door = sounds_mod.slug("סגירת דלת")
assert sounds_mod.ID_RE.match(door) and door == sounds_mod.slug("  סגירת דלת ") and door != sounds_mod.slug("פתיחת דלת")
assert sounds_mod.ID_RE.match(sounds_mod.slug("Дверь")) and sounds_mod.slug("דלת 2") != sounds_mod.slug("חלון 2")
assert sounds_mod.slug("!!") == "" and sounds_mod.slug("") == ""
named = sounds_mod.Sounds(pathlib.Path(tempfile.mkdtemp()) / "sounds.json", CATALOG)
made_he, why_he = named.add("סגירת דלת")
assert why_he == "" and made_he["name"] == "סגירת דלת" and made_he["source"] == "trained" and made_he["id"] == door
assert named.add("סגירת דלת")[1] == "a sound with this name already exists"
assert named.normalise_label(door) == door and door in named.labels()
# -- a sound's name in each language
multi, _ = named.update(door, {"names": {"en": " Door closing ", "ru": "", "he": "סגירת דלת", "xx": 5}})
assert multi["names"] == {"en": "Door closing", "he": "סגירת דלת"} and multi["name"] == "סגירת דלת"
assert named.get(door)["names"] == multi["names"]
assert sounds_mod.Sounds(named.path, CATALOG).get(door)["names"] == multi["names"]      # kept in the file
assert named.get("bark")["names"] == {} and named.update(door, {"names": "nonsense"})[0]["names"] == {}
print("labels ok")

# -- Range header
assert sentry.parse_range(None, 10) == (0, 9, False)
assert sentry.parse_range("bytes=2-5", 10) == (2, 5, True)
assert sentry.parse_range("bytes=4-", 10) == (4, 9, True)
assert sentry.parse_range("bytes=-3", 10) == (7, 9, True)
assert sentry.parse_range("bytes=0-999", 10) == (0, 9, True)
assert sentry.parse_range("bytes=20-30", 10) is None
assert sentry.parse_range("bytes=x-y", 10) is None
# -- a clip made louder for listening
import io as io_bytes  # noqa: E402
import wave as wave_bytes  # noqa: E402


def wav_of(values, width=2):
    out = io_bytes.BytesIO()
    with wave_bytes.open(out, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(width)
        wf.setframerate(8000)
        wf.writeframes(np.asarray(values, dtype=np.int16 if width == 2 else np.int8).tobytes())
    return out.getvalue()


def peak_of(data):
    with wave_bytes.open(io_bytes.BytesIO(data), "rb") as wf:
        assert wf.getframerate() == 8000 and wf.getnchannels() == 1
        return int(np.abs(np.frombuffer(wf.readframes(wf.getnframes()), dtype=np.int16).astype(np.int32)).max())


quiet_clip = wav_of([0, 500, -1000, 250])                      # about 30 dB under full scale
assert peak_of(sentry.loud_wav(quiet_clip)) == int(1000 * 0.9 * 32767 / 1000)      # the peak goes to 0.9
assert peak_of(sentry.loud_wav(wav_of([0, 10, -20]))) == 800                       # never more than 40 times
loud_already = wav_of([0, 30000, -100])
assert sentry.loud_wav(loud_already) == loud_already and sentry.loud_wav(wav_of([0, 0])) == wav_of([0, 0])
assert sentry.loud_wav(b"not a wav") == b"not a wav" and sentry.loud_wav(wav_of([1, 2], 1)) == wav_of([1, 2], 1)
# -- the wave of a clip, for drawing
ramp = wav_of([0, 0, 100, -100, 1000, -500, 0, 0])
shape = sentry.wave_shape(ramp, points=4)
assert shape == {"seconds": 0.0, "peak_db": -30.3, "peaks": [0.0, 0.1, 1.0, 0.0]}, shape
assert len(sentry.wave_shape(wav_of(list(range(1000))))["peaks"]) == 240
assert len(sentry.wave_shape(wav_of([5, 6, 7]))["peaks"]) == 3            # fewer samples than points
assert sentry.wave_shape(wav_of([0, 0]))["peaks"] == [0.0, 0.0]            # silence
assert sentry.wave_shape(b"nonsense") is None and sentry.wave_shape(wav_of([1, 2], 1)) is None
levels_state = sentry.State()
one_mic = {"id": "main", "name": "", "first": True}
for value in ["-40", "-30", "bad", "-20"]:
    levels_state.mic(one_mic, "level", value)
assert levels_state.mic_rows()[0]["levels"] == [-40.0, -30.0, -20.0]
for value in range(300):
    levels_state.mic(one_mic, "level", str(-value))
assert len(levels_state.mic_rows()[0]["levels"]) == 150 and levels_state.mic_rows()[0]["levels"][-1] == -299.0
print("range ok")


import json  # noqa: E402,F811

# -- cameras: files carry the event's name
class FakeMqtt:
    def __init__(self):
        self.raw = []

    def publish_raw(self, topic, payload):
        self.raw.append((topic, payload))


mq = FakeMqtt()
c = sentry.Cameras({"cameras": ["camera.Front_Gate", " camera.yard ", "camera.front_gate",
                              "light.x", "", "camera.bad-name"],
                  "camera_record_seconds": 10, "camera_cooldown_seconds": 30, "keep_events": 50}, mq)
assert c.cams == ["camera.front_gate", "camera.yard"], c.cams
calls = []


def fake(path, body=None, timeout=20):
    calls.append((path, body))
    if path == "camera_proxy/camera.yard":
        raise OSError("camera offline")
    return b"\xff\xd8jpeg"


c._call = fake
c.FOLDER = pathlib.Path(tempfile.mkdtemp())
c.capture("20260101-000000_{cam}_000005")
time.sleep(0.3)
files = sorted(f.name for f in c.FOLDER.iterdir())
assert files == ["20260101-000000_front_gate_000005.jpg"], files
assert all(sentry.EVENT_RE.match(f) for f in files)
assert mq.raw == [("picture", b"\xff\xd8jpeg")], mq.raw
rec = [b for p, b in calls if p == "services/camera/record"]
assert len(rec) == 2 and rec[0]["duration"] == 10
assert rec[0]["filename"] == "/media/sound_sentry/20260101-000000_front_gate_000005.mp4", rec
got = []
c.capture = lambda stamp, cams, record: got.append(stamp)
assert c.on_bark("20260101-000000", now=1000.0) is True
assert c.on_bark("20260101-000000", now=1010.0) is False
assert c.on_bark("20260101-000000", now=1031.0) is True
assert c.on_bark("20260101-000040", now=1032.0) is True   # a new event: always
time.sleep(0.2)
assert len(got) == 3 and got[0].startswith("20260101-000000_{cam}_"), got
assert sentry.Cameras({}, mq).on_bark("20260101-000000") is False
# what one sound asks for: its cameras and whether it wants a video
plan = sentry.Cameras({"cameras": ["camera.a", "camera.b"], "camera_record_seconds": 0}, mq)
assert plan.plan(None) == (["camera.a", "camera.b"], 0) and plan.plan({"cameras": None, "video": None}) == (["camera.a", "camera.b"], 0)
assert plan.plan({"cameras": ["camera.c"], "video": True}) == (["camera.c"], 20)      # no length set: 20 s
assert plan.plan({"cameras": [], "video": True}) == ([], 20) and plan.plan({"cameras": None, "video": False})[1] == 0
near = {"cameras": ["camera.yard", "not a camera"]}
assert plan.plan(None, near) == (["camera.yard"], 0)                                 # the microphone's own
assert plan.plan({"cameras": ["camera.c"]}, near)[0] == ["camera.c"]                 # the sound's come first
assert plan.plan({"cameras": []}, near)[0] == [] and plan.plan(None, {"cameras": None})[0] == ["camera.a", "camera.b"]
long = sentry.Cameras({"cameras": [], "camera_record_seconds": 45}, mq)
assert long.plan({"video": True}) == ([], 45) and long.plan({"cameras": ["camera.c"]}) == (["camera.c"], 45)
shots = []
long.capture = lambda stamp, cams, record: shots.append((cams, record))
assert long.on_bark("20260101-000100", cams=["camera.c"], record=0) is True          # no cameras in the options
assert long.on_bark("20260101-000200", cams=[], record=0) is False                    # this sound wants none
time.sleep(0.2)
assert shots == [(["camera.c"], 0)], shots
long._call = lambda path, body=None, timeout=20: json.dumps([
    {"entity_id": "camera.yard", "attributes": {"friendly_name": "Yard"}},
    {"entity_id": "light.kitchen", "attributes": {}},
    {"entity_id": "camera.gate", "attributes": {"friendly_name": "Front gate"}}]).encode()
assert long.available() == [{"id": "camera.gate", "name": "Front gate"}, {"id": "camera.yard", "name": "Yard"}]
print("cameras ok")

# -- the web page: events list and files, over real HTTP
sentry.EVENTS = folder
assert sentry.Page.allowed == {"172.30.32.2"}            # the default: Home Assistant ingress only
srv = ThreadingHTTPServer(("127.0.0.1", 0), sentry.Page)
threading.Thread(target=srv.serve_forever, daemon=True).start()
base = f"http://127.0.0.1:{srv.server_address[1]}"


def get(path, headers=None):
    req = urllib.request.Request(base + path, headers=headers or {})
    try:
        with urllib.request.urlopen(req, timeout=5) as r:
            return r.status, {k.title(): v for k, v in r.headers.items()}, r.read()
    except urllib.error.HTTPError as e:
        return e.code, {k.title(): v for k, v in e.headers.items()}, e.read()


import json  # noqa: E402
for path in ("/", "/api/events", "/api/bark", "/media/20260101-110000_yard_cam_3_110001.mp4"):
    assert get(path)[0] == 403, path                    # this test is not the ingress gateway
sentry.Page.allowed = frozenset({"127.0.0.1"})
st, hd, body = get("/api/events")
assert st == 200 and [e["id"] for e in json.loads(body)] == ["20260102-090000", "20260101-110000"]
st, hd, body = get("/media/20260101-110000_yard_cam_3_110001.mp4")
assert st == 200 and body == b"0123456789" and hd["Content-Type"] == "video/mp4"
st, hd, body = get("/media/20260101-110000_yard_cam_3_110001.mp4", {"Range": "bytes=2-5"})
assert st == 206 and body == b"2345" and hd["Content-Range"] == "bytes 2-5/10", (st, hd, body)
st, hd, body = get("/media/20260101-110000_yard_cam_3_110001.mp4", {"Range": "bytes=50-60"})
assert st == 416
assert get("/media/notes.txt")[0] == 404
assert get("/media/..%2F..%2Fetc%2Fpasswd")[0] == 404
assert get("/media/20260101-999999.wav")[0] == 404
st, hd, body = get("/")
assert st == 200 and b"tab-events" in body and "עברית".encode() in body
st, hd, body = get("/api/bark")
assert st == 200 and "threshold" in json.loads(body)


def post(path, payload, raw=None):
    data = raw if raw is not None else json.dumps(payload).encode()
    req = urllib.request.Request(base + path, data=data, headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=5) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        return e.code, e.read()


assert post("/api/label", {"id": "20260101-110000", "label": "not_bark"}) == (
    200, {"ok": True, "id": "20260101-110000", "label": "other"})
assert [e["label"] for e in json.loads(get("/api/events")[2]) if e["id"] == "20260101-110000"] == ["other"]
assert post("/api/label", {"id": "20260101-110000", "label": None})[1]["label"] is None
assert post("/api/label", {"id": "20260101-110000", "label": "meow"})[0] == 400
assert post("/api/label", {"id": "20260109-000000", "label": "bark"})[0] == 400
assert post("/api/label", None, raw=b"not json")[0] == 400
assert post("/api/label", {"label": "bark"})[0] == 400
assert post("/api/events", {"id": "20260101-110000", "label": "bark"})[0] == 404
# sounds: the list, a sound from the catalog, one of your own, and using it as a label
listed = json.loads(get("/api/sounds")[2])
assert listed["names"] == {} and listed["languages"] == ["en"]
st_n, with_names = post("/api/sounds", {"action": "add", "name": "Gate squeak", "names": {"he": "חריקת שער"}})
assert st_n == 200 and with_names["sound"]["names"] == {"he": "חריקת שער"} and with_names["sound"]["source"] == "trained"
assert post("/api/sounds", {"action": "remove", "id": "gate_squeak"})[0] == 200
st_q, quiet_add = post("/api/sounds", {"action": "add", "name": "Glass", "classes": ["Glass"], "enabled": False})
assert st_q == 200 and quiet_add["sound"]["enabled"] is False and quiet_add["sound"]["source"] == "general"
assert post("/api/sounds", {"action": "remove", "id": "glass"})[0] == 200
assert listed["training"] == {} and post("/api/train", {}) == (200, {"ok": False})   # no trainer here
assert [x["id"] for x in listed["sounds"]] == ["bark", "baby_cry"] and listed["labels"][-1] == "other"
assert listed["catalog"] == CATALOG
st, made = post("/api/sounds", {"action": "add", "name": "Doorbell", "classes": ["Doorbell", "Nonsense"]})
assert st == 200 and made["sound"] == {"id": "doorbell", "name": "Doorbell", "source": "general",
                                       "enabled": True, "classes": ["Doorbell"], "threshold": 0.3,
                                       "cameras": None, "video": None, "names": {}, "ignore": False}, made
st_g, noise = post("/api/sounds", {"action": "add", "name": "Truck outside", "ignore": True})
assert st_g == 200 and noise["sound"]["ignore"] is True and noise["sound"]["source"] == "trained", noise
assert post("/api/sounds", {"action": "remove", "id": noise["sound"]["id"]})[0] == 200
assert json.loads(get("/api/like?id=20260101-110000")[2]) == {"scores": {}}      # nothing learned: nothing to offer
assert json.loads(get("/api/like?id=../../etc/passwd")[2]) == {"scores": {}}
st_i, ign = post("/api/sounds", {"action": "update", "id": "doorbell", "ignore": True})
assert st_i == 200 and ign["sound"]["ignore"] is True
assert post("/api/sounds", {"action": "update", "id": "doorbell", "ignore": False})[1]["sound"]["ignore"] is False
# cameras per sound: its own list, none, or back to the options'
st, own = post("/api/sounds", {"action": "update", "id": "doorbell", "video": True,
                               "cameras": ["camera.front_door", "light.x", "camera.Bad Name", 7]})
assert st == 200 and own["sound"]["cameras"] == ["camera.front_door"] and own["sound"]["video"] is True
assert post("/api/sounds", {"action": "update", "id": "doorbell", "cameras": []})[1]["sound"]["cameras"] == []
back = post("/api/sounds", {"action": "update", "id": "doorbell", "cameras": None, "video": None})[1]["sound"]
assert back["cameras"] is None and back["video"] is None
assert listed["cameras"] == [] and listed["default_cameras"] == [] and listed["default_video"] is False
st, made = post("/api/sounds", {"action": "add", "name": "Washing machine beep"})
assert st == 200 and made["sound"]["id"] == "washing_machine_beep" and made["sound"]["source"] == "trained"
assert made["sound"]["enabled"] is False and "washing_machine_beep" in made["labels"]
assert post("/api/sounds", {"action": "add", "name": "Doorbell"})[0] == 400          # already there
assert post("/api/sounds", {"action": "add", "name": "!"})[0] == 400 and post("/api/sounds", {"action": "add", "name": "other"})[0] == 400
assert post("/api/label", {"id": "20260101-110000", "label": "washing_machine_beep"})[1]["label"] == "washing_machine_beep"
st, changed = post("/api/sounds", {"action": "update", "id": "baby_cry", "enabled": True, "threshold": 5})
assert st == 200 and changed["sound"]["enabled"] is True and changed["sound"]["threshold"] == 0.99
assert post("/api/sounds", {"action": "remove", "id": "bark"})[0] == 400            # built in
assert post("/api/sounds", {"action": "remove", "id": "washing_machine_beep"})[0] == 200
assert sentry.read_label(folder, "20260101-110000") is None                           # its label means nothing now
assert post("/api/sounds", {"action": "explode"})[0] == 400
stored = sounds_mod.Sounds(sentry.SOUNDS.path, CATALOG)                                # read back from the file
assert [x["id"] for x in stored.all()] == ["bark", "baby_cry", "doorbell"] and stored.get("baby_cry")["enabled"]
assert sounds_mod.slug("  Door bell! ") == "door_bell" and sounds_mod.slug("9 lives") == "s_9_lives" and sounds_mod.slug("!!") == ""
assert post("/api/record", {}) == (200, {"ok": True}) and sentry.RECORD.waiting() == {"main"}
assert sentry.RECORD.take("main") and not sentry.RECORD.waiting()
post("/api/label", {"id": "20260101-110000", "label": None})
# -- the microphones chosen on the page
SRC = "alsa_input.usb-Andrea_Comm_USB-SA-00.analog-stereo"
sentry.MIC_ROWS = folder / "microphone_rows.json"
sentry.MIC_SOURCES = lambda: {SRC: 2}
asked = []
sentry.RESTART = lambda: asked.append(1)
st, hd, body = get("/api/microphones")
mics_now = json.loads(body)
assert st == 200 and mics_now["rows"] == [] and mics_now["found"] == [
    {"source": SRC, "name": "Andrea Comm USB-SA", "channels": 2}] and mics_now["general"] == {"volume": 0, "gain_db": 0}
st, saved = post("/api/microphones", {"rows": [{"name": " Yard ", "device": SRC, "volume": 999, "gain_db": "6",
                                                "cameras": ["camera.Yard", "switch.x", 5]}]})
assert st == 200 and saved["restarting"] and saved["rows"] == [
    {"name": "Yard", "device": SRC, "volume": 150, "gain_db": 6, "cameras": ["camera.yard"]}], saved
time.sleep(1.4)
assert asked == [1]                                           # the App restarts itself with the choice
assert mics_mod.load_rows(sentry.MIC_ROWS) == saved["rows"] and json.loads(get("/api/microphones")[2])["rows"] == saved["rows"]
assert mics_mod.mic_list({"microphone_volume": 60, "microphones": saved["rows"]}, [SRC])[0] == {
    "id": "yard", "name": "Yard", "device": SRC, "volume": 150, "gain_db": 6, "cameras": ["camera.yard"],
    "listed": True, "first": True}
assert post("/api/microphones", {"rows": "x"})[0] == 400 and post("/api/microphones", {"rows": [1]})[0] == 400
assert post("/api/microphones", {"rows": [{}] * 9})[0] == 400
assert post("/api/microphones", {"rows": []})[0] == 200 and mics_mod.load_rows(sentry.MIC_ROWS) == []
assert mics_mod.load_rows(folder / "none.json") is None
# -- the long recording: Start to Stop, the page's door and its own limits
import longrec as longrec_mod  # noqa: E402
import wave as wave_mod  # noqa: E402
clock = [1_800_000_000.0]
told = []
lr = longrec_mod.LongRecording(folder / "recordings", 44_100, 2, lambda: None, max_minutes=2, keep=2,
                               log=lambda t: None, changed=lambda: told.append(1), clock=lambda: clock[0],
                               free=lambda p: 10**12)
sentry.LONGREC = lr
sentry.MICS = [{"id": "main", "name": "", "listed": False, "first": True}]
st, rec = post("/api/longrec", {"on": True})
assert st == 200 and rec["ok"] and rec["on"] and rec["files"][0].endswith(".wav"), rec
lr.feed("main", b"\x01\x00" * 882)                # 10 ms of stereo
lr.feed("other", b"\x01\x00" * 882)               # a microphone it was not started for: ignored
clock[0] += 61
assert json.loads(get("/api/longrec")[2])["minutes"] == 1.0
assert post("/api/longrec", {"on": "yes"})[0] == 400
st, rec = post("/api/longrec", {"on": False})
assert st == 200 and not rec["on"] and rec["last"]["minutes"] == 1.0 and told, rec
with wave_mod.open(str(folder / "recordings" / rec["last"]["files"][0])) as w:
    assert w.getnframes() == 441 and w.getnchannels() == 2
listed = json.loads(get("/api/longrec")[2])["recordings"]
assert len(listed) == 1 and not listed[0]["recording"]
# it stops by itself after the longest time
lr.start([("main", "")]); clock[0] += 121; lr._checked = 0; lr.feed("main", b"\x00\x00" * 882)
time.sleep(0.5)
assert not lr.on and "longest" in lr.why
# two microphones: a file each, named after the microphone; only the newest 2 are kept
for i in range(3):
    clock[0] += 5
    lr.start([("a", "Yard"), ("b", "Salon")]); lr.stop()
names = sorted(r["file"] for r in lr.recordings())
assert len(names) == 4 and all(n.endswith(("_Yard.wav", "_Salon.wav")) for n in names), names
# a full disk: not started
full = longrec_mod.LongRecording(folder / "rec2", 44_100, 2, lambda: None, log=lambda t: None, free=lambda p: 5)
assert not full.start([("main", "")])["on"] and full.why == "disk full"
# a file that can no longer be written: Stop still answers, and it stops by itself
class _Broken:
    def writeframes(self, data):
        raise OSError("Broken pipe")

    def close(self):
        pass


def _break(rec, ident):
    w = rec._writers[ident]
    w.wav.close()
    w.wav = _Broken()
    rec.feed(ident, b"\x00\x00" * 882)
    w.thread.join(timeout=5)
    assert w.failed and not w.thread.is_alive()
    return w


told.clear()
lr._checked = clock[0]                      # no 30-second check while it is fed
lr.start([("main", "")])
_break(lr, "main")
for _ in range(3100):                       # more than the queue holds
    lr.feed("main", b"\x00\x00" * 882)
ended = []
stopper = threading.Thread(target=lambda: ended.append(lr.stop()), daemon=True)
stopper.start(); stopper.join(timeout=10)
assert ended and not stopper.is_alive(), "stop() hangs after a failed write"
assert not lr.status()["on"] and lr.last["why"] == "stopped" and told, lr.last
assert len(lr.last["failed_files"]) == 1 and lr.last["dropped_chunks"] >= 3100, lr.last
clock[0] += 5
lr.start([("main", "")])
_break(lr, "main")
clock[0] += 31; lr.feed("main", b"\x00\x00" * 882)
for _ in range(50):
    if not lr.on and lr.last["why"] == "stopped: writing failed":
        break
    time.sleep(0.1)
assert not lr.on and lr.why == "stopped: writing failed", lr.why
# one of two files fails: the other goes on
clock[0] += 5
lr.start([("a", "Yard"), ("b", "Salon")])
_break(lr, "a")
clock[0] += 31; lr.feed("b", b"\x01\x00" * 882)
time.sleep(0.3)
assert lr.on and lr._writers["a"].told and not lr._writers["b"].failed
out = lr.stop()
assert len(out["last"]["failed_files"]) == 1 and "_Yard" in out["last"]["failed_files"][0], out
try:                                       # the MP3 path, where ffmpeg is installed here
    import imageio_ffmpeg
    exe = imageio_ffmpeg.get_ffmpeg_exe()
except Exception:  # noqa: BLE001
    exe = None
if exe:
    assert longrec_mod.clean_filter(0) is None and "afftdn=nr=40" in longrec_mod.clean_filter(99)
    mp = longrec_mod.LongRecording(folder / "rec3", 44_100, 2, lambda: exe, log=print, free=lambda p: 10**12)
    mp.start([("main", "")])
    tone = (np.sin(np.arange(44_100) * 2 * np.pi * 440 / 44_100) * 8000).astype(np.int16)
    two = np.repeat(tone, 2).tobytes()
    for k in range(0, len(two), 1764):
        mp.feed("main", two[k:k + 1764])
    out = mp.stop()
    mp3 = folder / "rec3" / out["last"]["files"][0]
    assert mp3.suffix == ".mp3" and mp3.stat().st_size > 4000, mp3.stat().st_size
    print("long recording mp3 ok", mp3.stat().st_size)
sentry.LONGREC = None
print("long recording ok")
sentry.RESTART = None
sentry.Page.allowed = sentry.INGRESS_ONLY
assert post("/api/label", {"id": "20260101-110000", "label": "bark"})[0] == 403     # not the gateway
assert sentry.read_label(folder, "20260101-110000") is None
srv.shutdown()
assert isinstance(sentry.os_threads(), dict)                          # empty where there is no /proc
prof = sentry.where_time_goes(0.3, 0.01)
assert isinstance(prof["system_threads_percent"], list)
assert prof["samples"] >= 5 and 0 <= prof["process_percent"] and isinstance(prof["found_at"], list)
assert all(len(row) == 3 for row in prof["found_at"]) and isinstance(prof["threads_percent"], dict)
print("web ok")
