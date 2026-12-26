"""Adds a natural, non-robotic neural voiceover (edge-tts) to data_shorts.mp4."""
from __future__ import annotations

import asyncio
import json
import shutil
import subprocess
from pathlib import Path


def resolve_ffmpeg() -> str:
    found = shutil.which("ffmpeg")
    if found:
        return found
    try:
        import imageio_ffmpeg
        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception:
        return "ffmpeg"

ROOT = Path(__file__).resolve().parent
DATA = json.loads((ROOT / "data.json").read_text(encoding="utf-8"))
VIDEO_IN = ROOT / "data_shorts.mp4"
VOICE_MP3 = ROOT / "voiceover.mp3"
VIDEO_OUT = ROOT / "data_shorts_voiced.mp4"

# Very natural, warm English narrator (no robotic cadence).
VOICE = "en-US-AndrewMultilingualNeural"
SCRIPT = " ".join(s["caption"].rstrip(".") + "." for s in DATA["scenes"])


async def synth() -> None:
    import edge_tts
    comm = edge_tts.Communicate(SCRIPT, VOICE, rate="+4%")
    await comm.save(str(VOICE_MP3))


def main() -> int:
    if not VIDEO_IN.exists():
        print(f"Missing {VIDEO_IN}. Run: node canvas_shorts/render.js data_shorts")
        return 1
    asyncio.run(synth())
    cmd = [
        resolve_ffmpeg(), "-y",
        "-i", str(VIDEO_IN),
        "-i", str(VOICE_MP3),
        "-filter_complex", "[0:a]volume=0.32[sfx];[1:a]volume=1.0[vo];[sfx][vo]amix=inputs=2:duration=first[a]",
        "-map", "0:v", "-map", "[a]",
        "-c:v", "copy", "-c:a", "aac", "-shortest",
        str(VIDEO_OUT),
    ]
    subprocess.run(cmd, check=True)
    print(f"Saved voiced video -> {VIDEO_OUT}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
