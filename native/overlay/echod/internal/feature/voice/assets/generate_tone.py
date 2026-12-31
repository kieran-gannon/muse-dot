#!/usr/bin/env python3
"""Deterministically synthesize the local voice-unavailable notification tone.

Output format: 24 kHz mono signed 16-bit little-endian PCM (`voice-unavailable.pcm`).
Uses only the Python standard library so the embedded asset is 100% original and
reproducible with zero third-party audio or TTS dependencies.
"""
import math
import struct
from pathlib import Path

RATE = 24000
PEAK = 0.35  # comfortable on Echo Dot 2 speaker without clipping

# (start_s, duration_s, freq_hz) — gentle two-tone descending chime (D5 -> A4)
NOTES = (
    (0.00, 0.14, 587.33),
    (0.20, 0.22, 440.00),
)
TOTAL_S = 0.50
FADE_S = 0.015


def envelope(t: float, duration: float) -> float:
    if t < 0 or t >= duration:
        return 0.0
    if t < FADE_S:
        return 0.5 * (1.0 - math.cos(math.pi * t / FADE_S))
    if t > duration - FADE_S:
        return 0.5 * (1.0 - math.cos(math.pi * (duration - t) / FADE_S))
    return 1.0


def synthesize() -> bytes:
    total = int(RATE * TOTAL_S)
    pcm = bytearray(total * 2)
    for i in range(total):
        t = i / RATE
        sample = 0.0
        for start, dur, freq in NOTES:
            local = t - start
            if 0.0 <= local < dur:
                env = envelope(local, dur)
                # Fundamental sine with light 2nd harmonic warmth
                phase = 2.0 * math.pi * freq * local
                sample += env * (0.85 * math.sin(phase) + 0.15 * math.sin(2.0 * phase))
        value = max(-32768, min(32767, round(sample * PEAK * 32767)))
        struct.pack_into("<h", pcm, i * 2, value)
    return bytes(pcm)


if __name__ == "__main__":
    out = Path(__file__).resolve().parent / "voice-unavailable.pcm"
    data = synthesize()
    out.write_bytes(data)
    print(f"Wrote {out.name}: {len(data)} bytes ({len(data) // 2} samples, {TOTAL_S:.2f}s @ {RATE} Hz)")
