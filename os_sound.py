"""Speech and beeps through the computer's own sound, for the simulated phone.

No Qt here and nothing to install: it uses what the OS already has.

  speech   macOS `say`; Windows the built-in System.Speech voice (one PowerShell
           kept running, so each sentence starts at once); Linux spd-say,
           espeak-ng or espeak
  beeps    a short sine-tone .wav made here, played by afplay (macOS), winsound
           (Windows) or paplay / pw-play / aplay (Linux)

Speech works like the IC7's phone page (6.15 sound test 5): sentences are
spoken in the order they were sent, each after the one before, so none are cut
off. Beeps play straight away, even over speech. say() hands back a Job whose
`done` event is set once that sentence has been spoken.
"""
import atexit
import base64
import collections
import io
import math
import os
import shutil
import struct
import subprocess
import sys
import tempfile
import threading
import wave

RATE = 22050
_NO_WINDOW = 0x08000000 if sys.platform == "win32" else 0   # CREATE_NO_WINDOW

# PowerShell kept running: reads one base64 (UTF-8) sentence per line, speaks
# it, answers "done". Base64 keeps quotes and accents out of the way.
_PS_SCRIPT = (
    "Add-Type -AssemblyName System.Speech;"
    "$s = New-Object System.Speech.Synthesis.SpeechSynthesizer;"
    "while ($true) {"
    " $l = [Console]::In.ReadLine(); if ($l -eq $null) { break };"
    " try { $s.Speak([Text.Encoding]::UTF8.GetString([Convert]::FromBase64String($l))) } catch {};"
    " [Console]::Out.WriteLine('done'); [Console]::Out.Flush() }"
)


def _which(*names):
    for n in names:
        if shutil.which(n):
            return n
    return None


def speech_backend():
    """What speaks, e.g. "say" (macOS), "Windows voice", "espeak-ng", or None."""
    if sys.platform == "darwin":
        return "say" if _which("say") else None
    if sys.platform == "win32":
        return "Windows voice" if _which("powershell", "powershell.exe") else None
    return _which("spd-say", "espeak-ng", "espeak")


def beep_backend():
    if sys.platform == "darwin":
        return "afplay" if _which("afplay") else None
    if sys.platform == "win32":
        return "winsound"
    return _which("paplay", "pw-play", "aplay")


class Job(object):
    """One sentence: `done` is set once it has been spoken (or given up on)."""
    def __init__(self, text):
        self.text = text
        self.done = threading.Event()


def speech_seconds(text):
    """Rough time to speak `text` (about 14 letters a second)."""
    return 0.3 + 0.07 * len(text)


def beep_seconds(ms, times):
    """How long beep_wav(pitch, ms, times) plays."""
    gap = min(max(ms, 60), 250)
    return (times * ms + (times - 1) * gap) / 1000.0


class _Speaker(object):
    def __init__(self):
        self.backend = speech_backend()
        self._cv = threading.Condition()
        self._queue = collections.deque()   # sentences waiting, in order
        self._proc = None               # the process speaking now
        self._ps = None                 # Windows: the PowerShell kept running
        self._stop = False
        self.speaking = ""
        self._thread = None

    def say(self, text):
        if not self.backend:
            return None
        job = Job(text)
        with self._cv:
            self._queue.append(job)
            if self._thread is None:
                self._thread = threading.Thread(target=self._run, name="os-speech", daemon=True)
                self._thread.start()
            self._cv.notify()
        return job

    @property
    def queued(self):
        return len(self._queue)

    def _run(self):
        while True:
            with self._cv:
                while not self._queue and not self._stop:
                    self._cv.wait()
                if self._stop:
                    return
                job = self._queue.popleft()
                self.speaking = job.text
            try:
                self._speak(job.text)
            except Exception as e:      # never let a voice problem stop the sim
                sys.stderr.write("[sound] speech failed: %s\n" % e)
            self.speaking = ""
            job.done.set()

    def _speak(self, text):
        b = self.backend
        if b == "Windows voice":
            for _ in range(2):          # restart PowerShell once if it died
                if self._ps is None or self._ps.poll() is not None:
                    enc = base64.b64encode(_PS_SCRIPT.encode("utf-16-le")).decode("ascii")
                    self._ps = subprocess.Popen(
                        [_which("powershell", "powershell.exe"), "-NoProfile", "-NonInteractive",
                         "-ExecutionPolicy", "Bypass", "-EncodedCommand", enc],
                        stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                        creationflags=_NO_WINDOW)
                try:
                    line = base64.b64encode(text.encode("utf-8")) + b"\n"
                    self._ps.stdin.write(line)
                    self._ps.stdin.flush()
                    if self._ps.stdout.readline():
                        return
                except (OSError, ValueError):
                    pass
                self._ps = None
            return
        if b == "say":
            cmd = ["say", "--", text]
        elif b == "spd-say":
            cmd = ["spd-say", "-w", "--", text]
        else:                           # espeak-ng / espeak
            cmd = [b, "--", text]
        self._proc = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                      stderr=subprocess.DEVNULL, creationflags=_NO_WINDOW)
        self._proc.wait()
        self._proc = None

    def close(self):
        with self._cv:
            self._stop = True
            self._queue.clear()
            self._cv.notify()
        for p in (self._proc, self._ps):
            try:
                if p and p.poll() is None:
                    p.kill()
            except Exception:
                pass


def beep_wav(pitch, ms, times):
    """WAV bytes: `times` sine beeps of `pitch` Hz, `ms` long each, with a short
    gap between them (soft 5 ms edges, so they don't click)."""
    n = int(RATE * ms / 1000.0)
    gap = int(RATE * min(max(ms, 60), 250) / 1000.0)   # as beep_seconds()
    edge = max(1, min(int(RATE * 0.005), n // 2))
    tone = bytearray()
    for i in range(n):
        env = min(1.0, i / float(edge), (n - 1 - i) / float(edge))
        tone += struct.pack("<h", int(12000 * env * math.sin(2 * math.pi * pitch * i / RATE)))
    silence = b"\0\0" * gap
    frames = silence.join([bytes(tone)] * times)
    buf = io.BytesIO()
    w = wave.open(buf, "wb")
    w.setnchannels(1)
    w.setsampwidth(2)
    w.setframerate(RATE)
    w.writeframes(frames)
    w.close()
    return buf.getvalue()


class OsSound(object):
    """say(text) and beep(pitch, ms, times) through the computer's speakers."""

    def __init__(self):
        self._speaker = _Speaker()
        self.beeper = beep_backend()
        self._dir = None
        self._players = []
        atexit.register(self.close)

    @property
    def voice(self):
        return self._speaker.backend

    @property
    def speaking(self):
        return self._speaker.speaking

    @property
    def queued(self):
        return self._speaker.queued

    def say(self, text):
        """Queue a sentence; returns its Job, or None if there is no voice."""
        return self._speaker.say(text)

    def _wav_file(self, pitch, ms, times):
        if self._dir is None:
            self._dir = tempfile.mkdtemp(prefix="ic7sim_beeps_")
        path = os.path.join(self._dir, "beep_%d_%d_%d.wav" % (pitch, ms, times))
        if not os.path.isfile(path):
            with open(path, "wb") as f:
                f.write(beep_wav(pitch, ms, times))
        return path

    def beep(self, pitch, ms, times):
        if not self.beeper:
            return False
        try:
            path = self._wav_file(pitch, ms, times)
            if self.beeper == "winsound":
                import winsound
                winsound.PlaySound(path, winsound.SND_FILENAME | winsound.SND_ASYNC)
            else:
                self._players = [p for p in self._players if p.poll() is None]
                self._players.append(subprocess.Popen(
                    [self.beeper, path], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL))
            return True
        except Exception as e:
            sys.stderr.write("[sound] beep failed: %s\n" % e)
            return False

    def close(self):
        self._speaker.close()
        for p in self._players:
            try:
                if p.poll() is None:
                    p.kill()
            except Exception:
                pass
        if self._dir:
            shutil.rmtree(self._dir, ignore_errors=True)
            self._dir = None
