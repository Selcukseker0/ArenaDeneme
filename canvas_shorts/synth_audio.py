"""Synthesize procedural WAV audio from events.json emitted by canvas_shorts/render.js."""
from __future__ import annotations

import json
import math
import struct
import sys
import wave
from pathlib import Path

SR = 44100


def main() -> int:
    events_path = Path(sys.argv[1])
    duration_s = float(sys.argv[2])
    out_wav = Path(sys.argv[3])
    events = json.loads(events_path.read_text(encoding="utf-8"))
    n = max(1, int(duration_s * SR))
    buf = [0.0] * n

    for ev in events:
        t0 = float(ev["t"])
        kind = ev["type"]
        start = int(t0 * SR)
        if kind == "tick":
            dur, f0, f1, amp = 0.03, 900.0, 500.0, 0.16
        elif kind == "ring_up":
            dur, f0, f1, amp = 0.35, 320.0, 960.0, 0.25
        elif kind == "boom":
            dur, f0, f1, amp = 0.55, 180.0, 45.0, 0.5
        elif kind == "whoosh":
            dur, f0, f1, amp = 0.16, 220.0, 440.0, 0.09
        elif kind == "ding":
            dur, f0, f1, amp = 0.28, 1046.0, 1046.0, 0.22
        elif kind == "beep":
            dur, f0, f1, amp = 0.12, 880.0, 880.0, 0.22
        else:  # win
            dur, f0, f1, amp = 0.5, 523.0, 1046.0, 0.3
        length = int(dur * SR)
        for i in range(length):
            idx = start + i
            if 0 <= idx < n:
                u = i / max(1, length)
                env = math.exp(-u * 4.5)
                freq = f0 + (f1 - f0) * u
                buf[idx] += amp * env * math.sin(2.0 * math.pi * freq * i / SR)

    with wave.open(str(out_wav), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(SR)
        raw = bytearray()
        for s in buf:
            raw += struct.pack("<h", int(max(-1.0, min(1.0, s)) * 32767))
        wf.writeframes(bytes(raw))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
