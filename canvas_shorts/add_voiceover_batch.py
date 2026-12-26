"""Adds natural edge-tts neural voiceover to all Veri Shorts folders in one command."""
from __future__ import annotations

import asyncio
import json
import shutil
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parent
FOLDERS = [
    "data_shorts",
    "data_shorts_seconds",
    "data_shorts_gold",
    "data_shorts_steps",
    "data_shorts_heartbeat",
    "data_shorts_water",
    "data_shorts_fold",
    "data_shorts_sun",
    "data_shorts_lightning",
    "data_shorts_ants",
]
VOICE = "en-US-AndrewMultilingualNeural"


def resolve_ffmpeg() -> str:
    found = shutil.which("ffmpeg")
    if found:
        return found
    try:
        import imageio_ffmpeg
        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception:
        return "ffmpeg"


async def synth(text: str, out_mp3: Path) -> None:
    import edge_tts
    await edge_tts.Communicate(text, VOICE, rate="+4%").save(str(out_mp3))


def main() -> int:
    ffmpeg = resolve_ffmpeg()
    for name in FOLDERS:
        d = ROOT / name
        video_in = d / f"{name}.mp4"
        data_json = d / "data.json"
        if not video_in.exists() or not data_json.exists():
            print(f"[skip] {name} (missing {video_in.name} or data.json)")
            continue
        data = json.loads(data_json.read_text(encoding="utf-8"))
        script = " ".join(s["caption"].rstrip(".") + "." for s in data["scenes"])
        mp3 = d / "voiceover.mp3"
        out = d / f"{name}_voiced.mp4"
        print(f"[tts] {name} ...")
        asyncio.run(synth(script, mp3))
        subprocess.run([
            ffmpeg, "-y",
            "-i", str(video_in),
            "-i", str(mp3),
            "-filter_complex", "[0:a]volume=0.30[sfx];[1:a]volume=1.0[vo];[sfx][vo]amix=inputs=2:duration=first[a]",
            "-map", "0:v", "-map", "[a]",
            "-c:v", "copy", "-c:a", "aac", "-shortest",
            str(out),
        ], check=True)
        print(f"[ok]  -> {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
