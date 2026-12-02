#!/usr/bin/env python3
"""Generate an original ambient track for the LeadGuard demo video.

Everything is synthesised from sine partials with the Python standard library,
so the result is royalty-free and reproducible offline. The track is a slow
four-chord loop (Am - F - C - G) with a soft pad, sub bass and sparse plucks.
"""

from __future__ import annotations

import math
import struct
import wave
from pathlib import Path

SR = 44100
DUR = 171.0
N = int(SR * DUR)
OUT = Path("/home/kate/LeadGuard/video/public/audio/music.wav")

# MIDI note -> Hz
def hz(midi: float) -> float:
    return 440.0 * 2.0 ** ((midi - 69.0) / 12.0)


CHORDS = [
    # name, pad notes, bass midi
    ("Am", [57, 60, 64], 45),
    ("F", [53, 57, 60], 41),
    ("C", [48, 52, 55], 36),
    ("G", [55, 59, 62], 43),
]
CHORD_LEN = 8.0
BARS = int(DUR / CHORD_LEN) + 1


def pad_note(freq: float, length: float, attack: float, release: float) -> list[float]:
    n = int(length * SR)
    buf = [0.0] * n
    na = int(attack * SR)
    nr = int(release * SR)
    tau = (length - release) * SR
    for i in range(n):
        if i < na:
            env = i / na
        elif i > tau:
            env = max(0.0, 1.0 - (i - tau) / nr)
        else:
            env = 1.0
        t = i / SR
        # slow breathing amplitude
        env *= 0.85 + 0.15 * math.sin(2 * math.pi * 0.07 * t)
        w = 2 * math.pi * freq
        det = 2 * math.pi * freq * 1.0016
        buf[i] = env * (
            1.00 * math.sin(w * t)
            + 0.35 * math.sin(2 * w * t + 0.4)
            + 0.12 * math.sin(3 * w * t + 1.1)
            + 0.45 * math.sin(det * t + 0.7)
        )
    return buf


def pluck(freq: float, length: float, amp: float) -> list[float]:
    n = int(length * SR)
    buf = [0.0] * n
    w = 2 * math.pi * freq
    for i in range(n):
        t = i / SR
        env = math.exp(-4.2 * t) * (1.0 - math.exp(-240.0 * t))
        buf[i] = amp * env * (math.sin(w * t) + 0.4 * math.sin(2 * w * t) + 0.12 * math.sin(3 * w * t))
    return buf


def bass_note(freq: float, length: float) -> list[float]:
    n = int(length * SR)
    buf = [0.0] * n
    w = 2 * math.pi * freq
    attack = 0.9
    for i in range(n):
        t = i / SR
        env = min(1.0, t / attack) * math.exp(-0.20 * t)
        buf[i] = 0.34 * env * (math.sin(w * t) + 0.18 * math.sin(2 * w * t))
    return buf


def mix_into(dst: list[float], src: list[float], start: int, gain: float) -> None:
    end = min(len(dst), start + len(src))
    for i in range(start, end):
        dst[i] += src[i - start] * gain


def lowpass(buf: list[float], cutoff: float) -> list[float]:
    a = 1.0 - math.exp(-2.0 * math.pi * cutoff / SR)
    y = 0.0
    out = [0.0] * len(buf)
    for i, x in enumerate(buf):
        y += a * (x - y)
        out[i] = y
    return out


def main() -> None:
    left = [0.0] * N
    right = [0.0] * N

    for bar in range(BARS):
        name, notes, bass = CHORDS[bar % len(CHORDS)]
        start = int(bar * CHORD_LEN * SR)
        length = CHORD_LEN + 2.0  # overlap into the next chord
        for j, midi in enumerate(notes):
            buf = pad_note(hz(midi), length, attack=1.4, release=2.2)
            mix_into(left, buf, start, 0.055)
            mix_into(right, buf, start + int((0.006 + 0.004 * j) * SR), 0.055)
        bb = bass_note(hz(bass), CHORD_LEN + 0.8)
        mix_into(left, bb, start, 1.0)
        mix_into(right, bb, start, 0.95)

        # sparse plucks, quarter-note grid, two per chord on alternating sides
        for k, offset in enumerate((1.0, 3.0, 5.0)):
            if (bar + k) % 3 == 0:
                continue
            midi = notes[(bar + k) % len(notes)] + 12
            p = pluck(hz(midi), 2.2, 0.085)
            pos = start + int(offset * SR)
            if (bar + k) % 2 == 0:
                mix_into(left, p, pos, 1.0)
                mix_into(right, p, pos + int(0.009 * SR), 0.55)
            else:
                mix_into(right, p, pos, 1.0)
                mix_into(left, p, pos + int(0.009 * SR), 0.55)

    left = lowpass(left, 2600.0)
    right = lowpass(right, 2600.0)

    # simple stereo delay for depth
    d = int(0.36 * SR)
    wet_l = [0.0] * N
    wet_r = [0.0] * N
    for i in range(N):
        wet_l[i] = left[i] + (wet_r[i - d] * 0.30 if i >= d else 0.0)
        wet_r[i] = right[i] + (wet_l[i - d] * 0.30 if i >= d else 0.0)
    for i in range(N):
        left[i] = left[i] * 0.78 + wet_l[i] * 0.22
        right[i] = right[i] * 0.78 + wet_r[i] * 0.22

    # master fades
    fade_in = int(2.5 * SR)
    fade_out = int(3.5 * SR)
    for i in range(N):
        g = 1.0
        if i < fade_in:
            g = i / fade_in
        if i > N - fade_out:
            g = min(g, (N - i) / fade_out)
        left[i] *= g
        right[i] *= g

    peak = max(max(abs(x) for x in left), max(abs(x) for x in right))
    gain = 0.72 / peak
    with wave.open(str(OUT), "wb") as w:
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(SR)
        frames = bytearray()
        for l, r in zip(left, right):
            frames += struct.pack("<hh", int(l * gain * 32767), int(r * gain * 32767))
        w.writeframes(bytes(frames))
    print(f"wrote {OUT} ({OUT.stat().st_size / 1e6:.1f} MB, {DUR:.1f}s)")


if __name__ == "__main__":
    main()
