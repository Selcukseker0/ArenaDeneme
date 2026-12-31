"""Synthesize procedural WAV audio from events.json emitted by canvas_shorts/render.js.

Two kinds of sound end up in the same track:

  - short effects ("ding", "tick", ...) that the drawing asks for
  - spoken lines ("speak") that teach the lesson out loud

The spoken lines are made with edge-tts and laid into the very same
buffer, sample by sample, so a line starts on the frame that shows it.

If the voice service cannot be reached the sound effects are still
written: a missing voice must never cost a whole upload.
"""
from __future__ import annotations

import asyncio
import json
import math
import shutil
import struct
import subprocess
import sys
import tempfile
import wave
from pathlib import Path

SR = 44100

# Turkish narrator. Same voice the Turkish quiz videos use, so the
# channel sounds like one channel.
VOICE = "tr-TR-AhmetNeural"
VOICE_RATE = "+6%"
VOICE_PITCH = "+0Hz"

# The voice service drops the connection now and then. The line is
# asked for again a few times before the failure is accepted.
VOICE_ATTEMPTS = 3
VOICE_RETRY_WAIT_S = 4

# How loud the voice is against the sound effects. The effects keep the
# level they always had: a video without a voice must sound exactly as
# it did before, because the other channels' videos are not touched.
VOICE_GAIN = 0.9
SFX_GAIN = 1.0


def resolve_ffmpeg() -> str:
    """Find ffmpeg, or the binary imageio-ffmpeg ships."""
    found = shutil.which("ffmpeg")
    if found:
        return found
    try:
        import imageio_ffmpeg

        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception:  # pragma: no cover - depends on the host
        return "ffmpeg"


def _speak(text: str, out_path: Path) -> None:
    """Ask the voice service for one line."""
    import edge_tts

    async def run() -> None:
        communicate = edge_tts.Communicate(
            text=text, voice=VOICE, rate=VOICE_RATE, pitch=VOICE_PITCH
        )
        await communicate.save(str(out_path))

    asyncio.run(run())


def _decode_to_samples(mp3_path: Path, work_dir: Path) -> list[float]:
    """Read an mp3 as mono 44.1 kHz samples in -1..1."""
    wav_path = work_dir / (mp3_path.stem + ".wav")
    subprocess.run(
        [
            resolve_ffmpeg(),
            "-y",
            "-i",
            str(mp3_path),
            "-ar",
            str(SR),
            "-ac",
            "1",
            "-c:a",
            "pcm_s16le",
            str(wav_path),
        ],
        capture_output=True,
        check=True,
    )
    with wave.open(str(wav_path), "rb") as wf:
        frames = wf.readframes(wf.getnframes())
    return [value / 32768.0 for value in struct.unpack(f"<{len(frames) // 2}h", frames)]


def add_voice(
    buf: list[float],
    events: list[dict],
    work_dir: Path,
) -> int:
    """Put every spoken line into the buffer. Returns how many landed."""
    spoken = 0
    for index, event in enumerate(events):
        if event.get("type") != "speak":
            continue
        text = str(event.get("text") or "").strip()
        if not text:
            continue
        mp3_path = work_dir / f"voice_{index}.mp3"
        last_error: Exception | None = None
        for attempt in range(1, VOICE_ATTEMPTS + 1):
            try:
                _speak(text, mp3_path)
                if not mp3_path.is_file() or mp3_path.stat().st_size == 0:
                    raise RuntimeError("the voice service returned an empty file")
                break
            except Exception as exc:  # noqa: BLE001 - the service fails in many ways
                last_error = exc
                mp3_path.unlink(missing_ok=True)
                if attempt >= VOICE_ATTEMPTS:
                    print(
                        f"[synth_audio] ses alinamadi ({text[:40]!r}): {exc}",
                        file=sys.stderr,
                    )
                    break
                print(
                    f"[synth_audio] ses servisi basarisiz, tekrar deneniyor "
                    f"({attempt}/{VOICE_ATTEMPTS}): {exc}",
                    file=sys.stderr,
                )
                asyncio.run(asyncio.sleep(VOICE_RETRY_WAIT_S))
        if not mp3_path.is_file():
            continue

        try:
            samples = _decode_to_samples(mp3_path, work_dir)
        except Exception as exc:  # noqa: BLE001 - a broken file must not stop the video
            print(f"[synth_audio] ses okunamadi: {exc}", file=sys.stderr)
            continue

        start = int(float(event.get("t") or 0.0) * SR)
        for offset, value in enumerate(samples):
            index_ = start + offset
            if 0 <= index_ < len(buf):
                buf[index_] += VOICE_GAIN * value
        spoken += 1
    return spoken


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
                buf[idx] += SFX_GAIN * amp * env * math.sin(2.0 * math.pi * freq * i / SR)

    spoken = 0
    if any(ev.get("type") == "speak" for ev in events):
        with tempfile.TemporaryDirectory() as tmp:
            spoken = add_voice(buf, events, Path(tmp))
        if spoken:
            print(f"[synth_audio] {spoken} anlatim satiri eklendi.")

    # Sum can go past the rails when the voice and an effect overlap.
    # Only a video that actually has a voice is scaled down; a video
    # without one keeps the level it always had.
    if spoken:
        peak = max((abs(value) for value in buf), default=0.0)
        if peak > 1.0:
            buf = [value / peak for value in buf]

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
