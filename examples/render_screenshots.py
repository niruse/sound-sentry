"""Render the example screenshots with invented sample data.

    python examples/render_screenshots.py

Two pictures are written to examples/images/:

  dashboard.png   examples/dashboard.yaml, drawn as HTML in Home Assistant's dark
                        style from the dashboard file itself (cards, names, templates);
  events-page.png       the App's own page (rootfs/opt/sound_sentry/html/main.html, the real
                        file) fed with invented bark events.

Nothing real is shown: the readings are placeholders and the camera pictures are drawn
shapes. Needs Chrome or Edge, and `pip install pyyaml jinja2 pillow`.
"""
from __future__ import annotations

import base64
import html
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

import jinja2
import yaml

HERE = Path(__file__).resolve().parent
OUT = HERE / "images"
PAGE = HERE.parent / "sound_sentry" / "rootfs" / "opt" / "sound_sentry" / "html" / "main.html"
NOW = datetime(2026, 5, 18, 21, 30, 12, tzinfo=timezone.utc)


def ago(**kw) -> datetime:
    return NOW - timedelta(**kw)


# --- invented sample readings ---------------------------------------------------------
STATES: dict[str, tuple[str, dict]] = {
    "binary_sensor.sound_sentry_barking": ("off", {}),
    "sensor.sound_sentry_bark_probability": ("7", {"unit": "%"}),
    "sensor.sound_sentry_bark_direction": ("90", {"unit": "°"}),
    "sensor.sound_sentry_microphone": ("alsa_input.usb-Example_USB_Microphone-00.analog-stereo", {}),
    "sensor.sound_sentry_self_test": ("found 17/17 barks, 0 false alarms", {}),
    "event.sound_sentry_bark": (ago(minutes=4).isoformat(),
                                {"probability": 0.96, "direction": 90, "event_type": "bark"}),
    "sensor.sound_sentry_input_level": ("-14", {"unit": "dB"}),
    "sensor.sound_sentry_second_opinion": ("bark", {}),
    "image.sound_sentry_last_bark_picture": (ago(minutes=4).isoformat(), {}),
}
BARKS = [ago(minutes=4), ago(minutes=47), ago(hours=1, minutes=52), ago(hours=5, minutes=10),
         ago(hours=9, minutes=31), ago(hours=20, minutes=5)]
EVENTS = [
    {"id": "20260518-212612", "audio": "20260518-212612.wav", "barks": 3, "probability": 0.96,
     "direction": 90, "audio_bark_at": 15.0, "sound_in_video": True, "label": "bark",
     "pictures": [{"camera": "yard", "at": "212612", "file": "yard.jpg"},
                  {"camera": "front_gate", "at": "212612", "file": "gate.jpg"}],
     "videos": [{"camera": "yard", "at": "212612", "file": "yard.mp4"},
                {"camera": "front_gate", "at": "212612", "file": "gate.mp4"}]},
    {"id": "20260518-204301", "audio": "20260518-204301.wav", "barks": 1, "probability": 0.91,
     "direction": 135, "audio_bark_at": 15.0, "sound_in_video": None, "label": None,
     "pictures": [{"camera": "yard", "at": "204301", "file": "yard.jpg"},
                  {"camera": "front_gate", "at": "204301", "file": "gate.jpg"}],
     "videos": [],
     "second_opinion": {"verdict": "bark", "dog": 0.62, "baby_cry": 0.01, "level_db": -11.4,
                        "top": [["Dog", 0.62], ["Bark", 0.55], ["Speech", 0.06]]}},
    {"id": "20260518-191544", "audio": "20260518-191544.wav", "barks": 1, "probability": 0,
     "direction": None, "audio_bark_at": 15.0, "sound_in_video": None, "label": "washing_machine_done",
     "kind": "unknown", "pictures": [], "videos": [],
     "second_opinion": {"verdict": "Beep, bleep", "dog": 0.0, "baby_cry": 0.0, "level_db": -18.0,
                        "top": [["Beep, bleep", 0.44], ["Microwave oven", 0.21], ["Alarm clock", 0.12]]}},
    {"id": "20260518-173020", "audio": "20260518-173020.wav", "barks": 1, "probability": 0,
     "direction": None, "audio_bark_at": 15.0, "sound_in_video": None, "label": None,
     "kind": "unknown", "pictures": [{"camera": "front_gate", "at": "173020", "file": "gate.jpg"}], "videos": [],
     "second_opinion": {"verdict": "Truck", "dog": 0.0, "baby_cry": 0.0, "level_db": -9.0,
                        "top": [["Truck", 0.51], ["Vehicle", 0.4], ["Engine", 0.22]]}},
    {"id": "20260518-064502", "audio": "20260518-064502.wav", "barks": 1, "probability": 0,
     "direction": None, "audio_bark_at": 15.0, "sound_in_video": None, "label": "garbage_truck",
     "kind": "unknown", "pictures": [], "videos": []},
]
LIKE = {"20260518-173020": {"garbage_truck": 0.86, "washing_machine_done": 0.04}}
LIVE = {"bark_probability": 0.07, "threshold": 0.88, "level": "-41", "version": "0.26.0",
        "microphone": STATES["sensor.sound_sentry_microphone"][0],
        "self_test": "found 17/17 barks, 0 false alarms",
        "microphones": [{"id": "main", "name": "", "microphone": STATES["sensor.sound_sentry_microphone"][0],
                         "level": "-41", "work_ms": 3.9, "bark_probability": 0.07,
                         "levels": [-47 + (i * 7 % 5) + (30 if i in (38, 39, 40, 97, 98) else 0) + (14 if 120 < i < 127 else 0)
                                    for i in range(150)]}]}


MICROPHONES = {
    "rows": [{"name": "Yard", "device": "alsa_input.usb-Array_Microphone-00.analog-stereo",
              "volume": 0, "gain_db": 0, "cameras": []}],
    "found": [{"source": "alsa_input.usb-Array_Microphone-00.analog-stereo", "name": "Array Microphone", "channels": 2},
              {"source": "alsa_input.usb-Webcam_C920-02.analog-stereo", "name": "Webcam C920", "channels": 2}],
    "general": {"volume": 60, "gain_db": 0}, "listening": []}
SOUNDS = {"labels": ["bark", "baby_cry", "doorbell", "washing_machine_done", "gate_squeak", "garbage_truck",
                     "neighbours_gate", "other"],
          "other": "other", "catalog": ["Baby cry, infant cry", "Doorbell", "Glass", "Smoke detector, smoke alarm"],
          "names": {}, "languages": ["en", "he", "ru"],
          "training": {"washing_machine_done": {"state": "ready", "accuracy": 0.94, "positives": 11,
                                                "negatives": 23, "needed": 8, "learning": False},
                       "gate_squeak": {"state": "collecting", "accuracy": None, "positives": 3,
                                       "negatives": 31, "needed": 8, "learning": False},
                       "garbage_truck": {"state": "ready", "accuracy": 0.91, "positives": 9,
                                         "negatives": 25, "needed": 8, "learning": False},
                       "neighbours_gate": {"state": "collecting", "accuracy": None, "positives": 2,
                                           "negatives": 32, "needed": 8, "learning": False}},
          "cameras": [{"id": "camera.yard", "name": "Yard"}, {"id": "camera.front_gate", "name": "Front gate"}],
          "default_cameras": ["camera.yard", "camera.front_gate"], "default_video": True,
          "sounds": [
              {"id": "bark", "name": "Dog bark", "source": "original", "enabled": True, "classes": [], "threshold": 0.3},
              {"id": "baby_cry", "name": "Baby crying", "source": "general", "enabled": True,
               "classes": ["Baby cry, infant cry"], "threshold": 0.3},
              {"id": "doorbell", "name": "Doorbell", "source": "general", "enabled": True,
               "classes": ["Doorbell"], "threshold": 0.3},
              {"id": "washing_machine_done", "name": "Washing machine done", "source": "trained",
               "enabled": True, "classes": [], "threshold": 0.3},
              {"id": "gate_squeak", "name": "Gate squeak", "source": "trained", "enabled": False,
               "classes": [], "threshold": 0.3},
              {"id": "garbage_truck", "name": "Garbage truck", "source": "trained", "enabled": True,
               "classes": [], "threshold": 0.3, "ignore": True},
              {"id": "neighbours_gate", "name": "Neighbour's gate", "source": "trained", "enabled": True,
               "classes": [], "threshold": 0.3, "ignore": True}]}


# --- pictures: drawn scenes, no real camera frames --------------------------------------
def scene(kind: str) -> str:
    """An SVG 'camera picture': a yard with a dog, or a gate at night."""
    if kind == "gate":
        body = ('<rect width="160" height="90" fill="#1b2230"/><rect y="62" width="160" height="28" fill="#2c2f36"/>'
                '<rect x="20" y="24" width="120" height="40" fill="#252b38"/>'
                + "".join(f'<rect x="{x}" y="28" width="3" height="36" fill="#5d6675"/>' for x in range(28, 136, 9))
                + '<rect x="20" y="24" width="120" height="4" fill="#6b7483"/>'
                  '<circle cx="132" cy="14" r="5" fill="#ffe9a8" opacity=".85"/>')
    else:
        body = ('<rect width="160" height="50" fill="#8fbbe0"/><rect y="50" width="160" height="40" fill="#5f8f4e"/>'
                '<rect x="0" y="34" width="160" height="16" fill="#a9895f"/>'
                + "".join(f'<rect x="{x}" y="34" width="1.5" height="16" fill="#8a6e49"/>' for x in range(6, 160, 12))
                + '<ellipse cx="92" cy="66" rx="15" ry="7" fill="#3a2e24"/><circle cx="108" cy="58" r="6" fill="#3a2e24"/>'
                  '<polygon points="105,53 107,46 110,53" fill="#3a2e24"/><rect x="82" y="70" width="3" height="9" fill="#3a2e24"/>'
                  '<rect x="99" y="70" width="3" height="9" fill="#3a2e24"/><path d="M77 64 q-8 -6 -5 -12" stroke="#3a2e24" stroke-width="3" fill="none"/>')
    label = "front gate" if kind == "gate" else "yard"
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 160 90">{body}'
            f'<text x="5" y="9" font-family="Arial" font-size="6" fill="#fff" opacity=".85">{label} (sample)</text></svg>')


def data_uri(svg: str) -> str:
    return "data:image/svg+xml;base64," + base64.b64encode(svg.encode()).decode()


# --- templates (the few helpers the example dashboard uses) ------------------------------
def relative_time(when: datetime) -> str:
    minutes = int((NOW - when).total_seconds() // 60)
    return f"{minutes} minutes" if minutes < 60 else f"{minutes // 60} hours"


ENV = jinja2.Environment()
ENV.globals.update(
    states=lambda e: STATES.get(e, ("unknown", {}))[0],
    is_state=lambda e, s: STATES.get(e, ("unknown", {}))[0] == s,
    state_attr=lambda e, a: STATES.get(e, ("", {}))[1].get(a),
    as_datetime=datetime.fromisoformat, relative_time=relative_time)


def markdown(text: str) -> str:
    out = []
    for line in ENV.from_string(text).render().splitlines():
        line = html.escape(line.strip())
        line = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", line)
        if line.startswith("## "):
            out.append(f"<h2>{line[3:]}</h2>")
        elif line:
            out.append(f"<p>{line}</p>")
    return "".join(out)


# --- cards ------------------------------------------------------------------------------
def shown(entity: str) -> str:
    state, attrs = STATES.get(entity, ("unknown", {}))
    if entity.startswith("binary_sensor."):
        return "Detected" if state == "on" else "Clear"
    return state + (" " + attrs["unit"] if attrs.get("unit") else "")


def graph(card) -> str:
    hours = card.get("hours_to_show", 24)
    if card["entities"][0]["entity"].startswith("binary_sensor."):
        bars = "".join(
            f'<rect x="{100 - (NOW - b).total_seconds() / 36 / hours:.1f}" y="0" width="0.6" height="10" fill="#ff9800"/>'
            for b in BARKS if (NOW - b).total_seconds() < hours * 3600)
        return ('<svg viewBox="0 0 100 10" preserveAspectRatio="none" class="strip">'
                f'<rect width="100" height="10" fill="#2f6f9f"/>{bars}</svg>')
    points, x = [], 0.0
    while x <= 100:
        y = 36 - (3 + (int(x * 7) % 5))
        for b in BARKS:
            if abs((100 - (NOW - b).total_seconds() / 36 / hours) - x) < 0.6:
                y = 4
        points.append(f"{x:.1f},{y}")
        x += 0.5
    return ('<svg viewBox="0 0 100 40" preserveAspectRatio="none" class="line">'
            '<line x1="0" y1="8.3" x2="100" y2="8.3" stroke="#f44336" stroke-width=".3" stroke-dasharray="1.5"/>'
            f'<polyline points="{" ".join(points)}" fill="none" stroke="#03a9f4" stroke-width=".5"/></svg>')


def card_html(card) -> str:
    kind = card["type"]
    wide = (card.get("grid_options") or {}).get("columns", 12) == 12
    cls = "card" + ("" if wide else " half")
    if kind == "markdown":
        return f'<div class="{cls} md">{markdown(card["content"])}</div>'
    if kind == "heading":
        return f'<div class="heading">{html.escape(card["heading"])}</div>'
    if kind == "gauge":
        value = float(STATES[card["entity"]][0])
        sev = card.get("severity", {})
        y, r = sev.get("yellow", 60), sev.get("red", 88)
        arc = lambda a, b, c: (f'<path d="M {50 - 40 * __import__("math").cos(a * 3.14159 / 100):.2f} '  # noqa: E731
                               f'{50 - 40 * __import__("math").sin(a * 3.14159 / 100):.2f} A 40 40 0 0 1 '
                               f'{50 - 40 * __import__("math").cos(b * 3.14159 / 100):.2f} '
                               f'{50 - 40 * __import__("math").sin(b * 3.14159 / 100):.2f}" stroke="{c}" stroke-width="12" fill="none"/>')
        needle = (f'<line x1="50" y1="50" x2="{50 - 34 * __import__("math").cos(value * 3.14159 / 100):.2f}" '
                  f'y2="{50 - 34 * __import__("math").sin(value * 3.14159 / 100):.2f}" stroke="#e1e1e1" stroke-width="2"/>')
        return (f'<div class="{cls} gauge"><svg viewBox="0 0 100 56">{arc(0, y, "#43a047")}{arc(y, r, "#ffa600")}'
                f'{arc(r, 100, "#db4437")}{needle}</svg><div class="gv">{value:.0f}%</div>'
                f'<div class="gn">{html.escape(card.get("name", ""))}</div></div>')
    if kind == "tile":
        return (f'<div class="{cls} tile"><div class="dot"></div><div><div class="tn">{html.escape(card.get("name", ""))}</div>'
                f'<div class="ts">{html.escape(shown(card["entity"]))}</div></div></div>')
    if kind == "picture-entity":
        return (f'<div class="{cls} pic"><img src="{data_uri(scene("yard"))}">'
                f'<div class="cap">{html.escape(card.get("name", ""))}</div></div>')
    if kind == "button":
        return f'<div class="{cls} button"><div class="bi">▦</div>{html.escape(card.get("name", ""))}</div>'
    if kind == "history-graph":
        return f'<div class="{cls}"><div class="title">{html.escape(card["title"])}</div>{graph(card)}</div>'
    if kind == "logbook":
        rows = "".join(
            f'<div class="row"><span class="dot"></span><span>Sound Sentry Bark detected an event</span>'
            f'<span class="when">{relative_time(b)} ago</span></div>' for b in BARKS)
        return f'<div class="{cls}"><div class="title">{html.escape(card["title"])}</div>{rows}</div>'
    return f'<div class="{cls}">{html.escape(kind)}</div>'


CSS = """
body{margin:0;background:#111;color:#e1e1e1;font:14px/1.4 Roboto,"Segoe UI",Arial,sans-serif}
.bar{background:#1c1c1c;padding:14px 20px;font-size:18px;border-bottom:1px solid #2a2a2a}
.cols{display:grid;grid-template-columns:1fr 1fr;gap:16px;padding:16px;align-items:start}
.sec{display:flex;flex-wrap:wrap;gap:8px}
.card{background:#1c1c1c;border:1px solid #2e2e2e;border-radius:12px;padding:14px;width:100%;box-sizing:border-box}
.half{width:calc(50% - 4px)}
.md h2{margin:0 0 6px;font-size:22px}.md p{margin:0;color:#c4c4c4}
.heading{width:100%;font-size:16px;font-weight:500;padding:4px 2px}
.gauge{text-align:center}.gauge svg{width:62%}.gv{font-size:26px;margin-top:-18px}.gn{color:#9e9e9e;margin-top:4px}
.tile{display:flex;gap:12px;align-items:center}.dot{width:10px;height:10px;border-radius:50%;background:#03a9f4;flex:none}
.tile .dot{width:36px;height:36px;background:#03a9f433;border:2px solid #03a9f4;box-sizing:border-box}
.tn{font-weight:500}.ts{color:#9e9e9e;font-size:12px;word-break:break-all}
.pic{padding:0;overflow:hidden;position:relative}.pic img{width:100%;display:block}
.cap{position:absolute;left:0;right:0;bottom:0;background:#0009;padding:8px 12px}
.button{text-align:center;color:#03a9f4}.bi{font-size:30px;line-height:1.1}
.title{font-size:16px;margin-bottom:10px}.strip{width:100%;height:26px;border-radius:4px}.line{width:100%;height:150px}
.row{display:flex;gap:10px;align-items:center;padding:7px 0;border-top:1px solid #2a2a2a}.when{margin-left:auto;color:#9e9e9e}
.note{position:fixed;right:10px;bottom:6px;color:#666;font-size:11px}
"""


def dashboard_html() -> str:
    view = yaml.safe_load((HERE / "dashboard.yaml").read_text(encoding="utf-8"))["views"][0]
    cols = "".join('<div class="sec">' + "".join(card_html(c) for c in s["cards"]) + "</div>"
                   for s in view["sections"])
    return (f'<!doctype html><meta charset="utf-8"><style>{CSS}</style><div class="bar">{html.escape(view["title"])}</div>'
            f'<div class="cols">{cols}</div><div class="note">Sample data</div>')


def page_html(tab: str = "events", lang: str = "en", help_open: bool = False, ignoring: bool = False) -> str:
    """The App's real page on one of its tabs, with fetch() answered from the invented data."""
    page = PAGE.read_text(encoding="utf-8")
    sounds = dict(SOUNDS)
    if lang != "en":                      # the real translated names of the catalog
        models = PAGE.parent.parent / "models"
        import zipfile
        with zipfile.ZipFile(models / "yamnet.tflite") as packed:
            sounds["catalog"] = packed.read(packed.namelist()[0]).decode().splitlines()
        sounds["names"] = {lang: (models / f"names_{lang}.txt").read_text(encoding="utf-8").splitlines()}
    pics = {"yard": data_uri(scene("yard")), "gate": data_uri(scene("gate"))}
    stub = f"""<script>
const SAMPLE = {{'api/bark': {json.dumps(LIVE)},
  'api/events': {json.dumps(EVENTS)},
  'api/sounds': {json.dumps(sounds)},
  'api/microphones': {json.dumps(MICROPHONES)}}};
const WAVE = {{seconds: 30, peak_db: -9.5, peaks: Array.from({{length: 240}}, (_, i) =>
  Math.min(1, 0.04 + 0.03 * Math.abs(Math.sin(i * 1.7)) + ([118, 122, 127, 131, 140].some(b => Math.abs(i - b) < 2) ? 0.5 + 0.5 * Math.abs(Math.sin(i)) : 0)))}};
const LIKE = {json.dumps(LIKE)};
window.fetch = async url => ({{json: async () => url.includes('wave=1') ? WAVE
  : url.startsWith('api/like') ? {{scores: LIKE[url.split('=')[1]] || {{}}}} : SAMPLE[url]}});
if ({json.dumps(ignoring)}) addEventListener('load', () => setTimeout(() => {{   // the unnamed noises, "Ignore…" open
  const pick = document.getElementById('filter');
  pick.value = 'unknown'; pick.dispatchEvent(new Event('change'));
  setTimeout(() => [...document.querySelectorAll('.labels button')].find(b => b.textContent.includes('…') && !b.nextElementSibling.querySelector('.suggest')).click(), 600);
}}, 900));
try {{ localStorage.setItem('sentry-lang', {json.dumps(lang)}); localStorage.setItem('sentry-tab', {json.dumps(tab)}); }} catch (e) {{}}
if ({json.dumps(help_open)}) addEventListener('load', () => document.querySelectorAll('section.on details.help').forEach(d => {{ d.open = true; }}));
const PICS = {json.dumps(pics)};
setInterval(() => {{                       // drawn pictures instead of camera files
  document.querySelectorAll('.stage img, .stage video').forEach(m => {{
    if (m.dataset.done) return;
    const img = document.createElement('img');
    img.dataset.done = 1;
    img.src = PICS[m.getAttribute('src').includes('gate') ? 'gate' : 'yard'];
    const wrap = document.createElement('div');
    wrap.style.cssText = 'position:relative;height:100%';
    wrap.append(img);
    if (m.tagName === 'VIDEO') {{
      const play = document.createElement('div');
      play.textContent = '▶';
      play.style.cssText = 'position:absolute;inset:0;display:flex;align-items:center;justify-content:center;font-size:44px;color:#fff;text-shadow:0 0 12px #000';
      wrap.append(play);
    }}
    m.replaceWith(wrap);
  }});
}}, 100);
</script>"""
    return page.replace("<script>", stub + "<script>", 1)


def trim(path: Path) -> None:
    """Crop the empty page background below the last card (keeps a margin)."""
    from PIL import Image

    image = Image.open(path).convert("RGB")
    width, height = image.size
    background = image.getpixel((5, height - 5))
    bottom = height
    for y in range(height - 1, 0, -4):
        row = image.crop((0, y, width - 140, y + 1)).getcolors(64) or [(1, (0, 0, 0)), (1, (1, 1, 1))]
        if len(row) > 1 or row[0][1] != background:
            bottom = min(height, y + 24)
            break
    image.crop((0, 0, width, max(bottom, 300))).save(path, optimize=True)


def browser() -> str:
    for path in (shutil.which("chrome"), shutil.which("google-chrome"), shutil.which("msedge"),
                 r"C:\Program Files\Google\Chrome\Application\chrome.exe",
                 r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"):
        if path and os.path.exists(path):
            return path
    sys.exit("Chrome or Edge is needed")


def main() -> None:
    OUT.mkdir(exist_ok=True)
    exe, tmp = browser(), Path(tempfile.mkdtemp())
    dark = "--force-dark-mode"
    for name, page, width, scheme in (("dashboard", dashboard_html(), 1180, None),
                                      ("events-page", page_html("events"), 1000, dark),
                                      ("page-live", page_html("live", help_open=True), 1000, dark),
                                      ("page-sounds", page_html("sounds"), 1000, dark),
                                      ("page-status", page_html("status", help_open=True), 1000, dark),
                                      ("page-ignore", page_html("events", ignoring=True), 1000, dark),
                                      ("page-events-he", page_html("events", "he", help_open=True), 520, dark)):
        src = tmp / f"{name}.html"
        src.write_text(page, encoding="utf-8")
        target = OUT / f"{name}.png"
        cmd = [exe, "--headless=new", "--disable-gpu", "--hide-scrollbars", f"--window-size={width},1900",
               "--virtual-time-budget=4000", f"--screenshot={target}", src.as_uri()]
        if scheme:
            cmd.insert(1, scheme)
        subprocess.run(cmd, check=True, capture_output=True, timeout=90)
        trim(target)
        print("wrote", target.relative_to(HERE.parent))


if __name__ == "__main__":
    main()
