"""Countdown sound for rock paper scissors (macOS afplay, no extra packages).

The whole countdown is ONE wav file: a short tick on beats 0, 1, 2 and a higher, longer tone on
SHOOT (beat 3). It is started once at countdown start, so the beat spacing inside it is exact;
the only error is afplay's start-up delay (not measured yet), which shifts all sounds equally.

    path = make_countdown_wav(beat=0.5)
    snd = play(path)          # non-blocking; returns the process (or None if afplay is missing)
    stop(snd)                 # e.g. when the round is aborted
"""
import math
import os
import shutil
import struct
import subprocess
import tempfile
import wave

RATE = 22050
TICK_HZ, TICK_S = 880.0, 0.06       # beats 1, 2, 3
SHOOT_HZ, SHOOT_S = 1760.0, 0.25    # SHOOT: one octave higher, 4x longer
VOLUME = 0.5


def _tone(freq, dur):
    n = int(RATE * dur)
    fade = max(1, int(RATE * 0.005))   # 5 ms fade in/out: no clicks
    out = []
    for i in range(n):
        env = min(1.0, i / fade, (n - 1 - i) / fade)
        out.append(VOLUME * env * math.sin(2 * math.pi * freq * i / RATE))
    return out


def countdown_samples(beat=0.5, n_beats=3):
    """Samples (floats -1..1) with ticks at k*beat (k < n_beats) and the SHOOT tone at n_beats*beat."""
    total = n_beats * beat + SHOOT_S + 0.05
    buf = [0.0] * int(RATE * total)
    events = [(k * beat, TICK_HZ, TICK_S) for k in range(n_beats)] + [(n_beats * beat, SHOOT_HZ, SHOOT_S)]
    for t0, f, d in events:
        start = int(round(t0 * RATE))
        for i, v in enumerate(_tone(f, d)):
            buf[start + i] += v
    return buf


def make_countdown_wav(beat=0.5, path=None):
    """Write the countdown wav (16-bit mono) and return its path."""
    path = path or os.path.join(tempfile.gettempdir(), f"rps_countdown_{int(beat * 1000)}ms.wav")
    samples = countdown_samples(beat)
    with wave.open(path, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(RATE)
        w.writeframes(b"".join(struct.pack("<h", int(max(-1, min(1, s)) * 32767)) for s in samples))
    return path


def available():
    return shutil.which("afplay") is not None


def play(path):
    """Start playing without waiting. Returns the process, or None if afplay is not available."""
    if not available():
        return None
    return subprocess.Popen(["afplay", path], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def stop(proc):
    if proc is not None and proc.poll() is None:
        proc.terminate()
