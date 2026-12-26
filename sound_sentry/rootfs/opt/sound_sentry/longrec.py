"""A long recording: every microphone's sound, without a break, from Start until Stop.

Started and stopped from Home Assistant (an MQTT switch) or the page. Each listened-to
microphone writes its own file in /media/sound_sentry/recordings: an MP3 through ffmpeg
(about 22 MB an hour), or a WAV when there is no ffmpeg. It stops by itself after
`max_minutes`, or when the disk has less than MIN_FREE left, so a forgotten switch does
not fill the disk. The newest `keep` recordings are kept (0 = all).

The listeners call feed() for every 10 ms of sound; when nothing is recording it only
reads a flag. Writing happens in a thread of each file's own, so a slow disk never
holds up the bark detection.
"""

from __future__ import annotations

import datetime as dt
import queue
import shutil
import subprocess
import threading
import time
import wave
from pathlib import Path
from typing import Callable

MIN_FREE = 1_000_000_000          # stop below 1 GB free
NAME_FMT = "%Y-%m-%d_%H-%M-%S"


def clean_filter(strength: int) -> str | None:
    """The ffmpeg filters for a cleaner recording: no rumble under 80 Hz, the steady hiss
    of the microphone taken out (`strength` dB, 0 = keep the sound as it was), and quiet
    voices brought up. Chosen by ear on the Andrea mic in a quiet room (12-23)."""
    if strength <= 0:
        return None
    return f"highpass=f=80,afftdn=nr={min(int(strength), 40)}:nf=-40:tn=1,dynaudnorm=f=250:g=15"


class _Writer:
    """One file, fed from a queue by its own thread."""

    def __init__(self, path: Path, rate: int, channels: int, exe: str | None, log,
                 clean: str | None = None) -> None:
        self.path, self.log = path, log
        self.q: queue.Queue = queue.Queue(maxsize=3000)      # 30 s of sound
        self.dropped = 0
        self.failed = False           # writing broke (ffmpeg died, the disk gave an error)
        self.told = False             # the failure was logged by the recording
        self.proc = None
        self.wav = None
        if exe:
            self.proc = subprocess.Popen(
                [exe, "-hide_banner", "-loglevel", "error", "-f", "s16le", "-ar", str(rate),
                 "-ac", str(channels), "-i", "pipe:0", "-ac", "1", "-ar", "22050",
                 *(["-af", clean] if clean else []),
                 "-c:a", "libmp3lame", "-b:a", "48k", "-y", str(path)],
                stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
        else:
            self.wav = wave.open(str(path), "wb")
            self.wav.setnchannels(channels)
            self.wav.setsampwidth(2)
            self.wav.setframerate(rate)
        self.thread = threading.Thread(target=self._run, daemon=True, name=f"longrec-{path.stem}")
        self.thread.start()

    def put(self, data: bytes) -> None:
        if self.failed:               # nobody reads the queue any more
            self.dropped += 1
            return
        try:
            self.q.put_nowait(data)
        except queue.Full:
            self.dropped += 1

    def _run(self) -> None:
        while True:
            data = self.q.get()
            if data is None:
                break
            try:
                if self.proc is not None:
                    self.proc.stdin.write(data)
                else:
                    self.wav.writeframes(data)
            except (OSError, ValueError) as err:
                self.failed = True
                self.log(f"writing {self.path.name} failed: {err}")
                break
        try:
            if self.proc is not None:
                # communicate() closes stdin itself; closing it first makes it fail
                _, err = self.proc.communicate(timeout=60)
                if self.proc.returncode:
                    self.log(f"ffmpeg ended with {self.proc.returncode}: {err.decode(errors='replace')[-300:]}")
            else:
                self.wav.close()
        except Exception as err:  # noqa: BLE001
            self.log(f"closing {self.path.name} failed: {err}")

    def close(self) -> None:
        # Waits for room, so everything before it is written - but only while the thread
        # still reads the queue: after a failed write it has ended and a full queue would
        # hold the caller for ever.
        until = time.monotonic() + 90
        while self.thread.is_alive() and not self.failed and time.monotonic() < until:
            try:
                self.q.put(None, timeout=0.2)
                break
            except queue.Full:
                continue
        self.thread.join(timeout=90)


class LongRecording:
    def __init__(self, folder: Path, rate: int, channels: int, ffmpeg: Callable[[], str | None],
                 max_minutes: int = 240, keep: int = 20, log: Callable[[str], None] = print,
                 denoise: int = 20,
                 changed: Callable[[], None] | None = None, clock: Callable[[], float] = time.time,
                 free: Callable[[Path], int] | None = None) -> None:
        self.folder, self.rate, self.channels = folder, rate, channels
        self.ffmpeg, self.log, self.changed, self.clock = ffmpeg, log, changed, clock
        self.max_minutes, self.keep = max(1, int(max_minutes)), max(0, int(keep))
        self.clean = clean_filter(int(denoise))
        self.free = free or (lambda p: shutil.disk_usage(p).free)
        self._lock = threading.Lock()
        self._writers: dict[str, _Writer] = {}
        self._mics: list[str] = []
        self.on = False
        self.started_at: float | None = None
        self.name: str | None = None
        self.last: dict | None = None         # the recording that ended last
        self.why: str | None = None           # why it stopped
        self._checked = 0.0

    # -- the switch -------------------------------------------------------------------
    def start(self, mics: list[tuple[str, str]]) -> dict:
        """mics: (id, short name) of every microphone listened to."""
        with self._lock:
            if self.on:
                return self.status()
            self.folder.mkdir(parents=True, exist_ok=True)
            if self.free(self.folder) < MIN_FREE:
                self.why = "disk full"
                self.log("not started: less than 1 GB free")
                return self.status()
            exe = self.ffmpeg()
            ext = "mp3" if exe else "wav"
            self.name = dt.datetime.fromtimestamp(self.clock()).strftime(NAME_FMT)
            many = len(mics) > 1
            for ident, short in mics:
                file = self.folder / f"{self.name}{'_' + short if many and short else ''}.{ext}"
                try:
                    self._writers[ident] = _Writer(file, self.rate, self.channels, exe, self.log, self.clean)
                except OSError as err:
                    self.log(f"could not start {file.name}: {err}")
            if not self._writers:
                self.why = "could not start"
                return self.status()
            self.on, self.started_at, self.why = True, self.clock(), None
            self.log(f"started: {[w.path.name for w in self._writers.values()]}")
        self._tell()
        return self.status()

    def stop(self, why: str = "stopped") -> dict:
        with self._lock:
            if not self.on:
                return self.status()
            self.on = False
            writers, self._writers = self._writers, {}
            minutes = round((self.clock() - (self.started_at or self.clock())) / 60, 1)
        for w in writers.values():
            w.close()
        files = [w.path.name for w in writers.values() if w.path.exists()]
        dropped = sum(w.dropped for w in writers.values())
        self.last = {"name": self.name, "files": files, "minutes": minutes, "why": why,
                     "dropped_chunks": dropped,
                     "failed_files": [w.path.name for w in writers.values() if w.failed]}
        self.why = why
        self.log(f"{why} after {minutes} min: {files}" + (f", {dropped} chunks lost" if dropped else ""))
        self.prune()
        self._tell()
        return self.status()

    # -- from the listeners -----------------------------------------------------------
    def feed(self, mic_id: str, data: bytes) -> None:
        if not self.on:
            return
        w = self._writers.get(mic_id)
        if w is not None:
            w.put(data)
        now = self.clock()
        if now - self._checked >= 30:
            self._checked = now
            reason = None
            if self.started_at is not None and now - self.started_at >= self.max_minutes * 60:
                reason = f"stopped after the longest time ({self.max_minutes} min)"
            elif self._all_failed():
                reason = "stopped: writing failed"
            else:
                try:
                    if self.free(self.folder) < MIN_FREE:
                        reason = "stopped: disk almost full"
                except OSError:
                    pass
            if reason:
                threading.Thread(target=self.stop, args=(reason,), daemon=True).start()
            else:
                self._tell()

    def _all_failed(self) -> bool:
        """True when no file is being written any more. A file that failed while another
        goes on is logged once and the recording carries on."""
        writers = list(self._writers.values())
        for w in writers:
            if w.failed and not w.told:
                w.told = True
                self.log(f"{w.path.name} is no longer written; the rest of it is lost")
        return bool(writers) and all(w.failed for w in writers)

    # -- what is shown ----------------------------------------------------------------
    def minutes(self) -> float:
        if not self.on or self.started_at is None:
            return 0.0
        return round((self.clock() - self.started_at) / 60, 1)

    def status(self) -> dict:
        return {"on": self.on, "minutes": self.minutes(), "name": self.name if self.on else None,
                "max_minutes": self.max_minutes, "last": self.last, "why": self.why,
                "files": [w.path.name for w in self._writers.values()]}

    def recordings(self) -> list[dict]:
        try:
            files = sorted((f for f in self.folder.iterdir() if f.suffix in (".mp3", ".wav")),
                           key=lambda f: f.name, reverse=True)
        except OSError:
            return []
        busy = {w.path.name for w in self._writers.values()}
        return [{"file": f.name, "bytes": f.stat().st_size, "recording": f.name in busy} for f in files]

    def prune(self) -> int:
        if self.keep <= 0:
            return 0
        names = sorted({r["file"].split("_")[0] + "_" + r["file"].split("_")[1][:8]
                        for r in self.recordings() if not r["recording"] and r["file"].count("_") >= 1},
                       reverse=True)
        old = set(names[self.keep:])
        gone = 0
        for r in self.recordings():
            parts = r["file"].split("_")
            if len(parts) >= 2 and parts[0] + "_" + parts[1][:8] in old:
                try:
                    (self.folder / r["file"]).unlink()
                    gone += 1
                except OSError:
                    pass
        return gone

    def _tell(self) -> None:
        if self.changed is not None:
            try:
                self.changed()
            except Exception:  # noqa: BLE001
                pass
