"""Give the Veri Shorts a voice that keeps up with the picture.

The picture is a series of scenes, each five seconds long, and each
scene shows one number. The voice has to say that number while it is on
the screen, not all five numbers in a row at the start and then silence
for ten seconds.

So every caption is spoken on its own, and each one is placed at the
moment its scene begins. A caption that is longer than its scene is
reported, because it means the voice and the picture have drifted
apart.

Usage:
    python -m canvas_shorts.add_voiceover_batch [folder ...]
"""

from __future__ import annotations

import asyncio
import json
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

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
    "data_shorts_lightyear",
    "data_shorts_emails",
    "data_shorts_neurons",
    "data_shorts_hairs",
    "data_shorts_words",
    "data_shorts_birds",
    "data_shorts_bloodcells",
    "data_shorts_trees",
    "data_shorts_sand",
]

VOICE = "en-US-AndrewMultilingualNeural"

# The voice is a little faster than a person talks, so that a caption
# of five or six words fits inside its five seconds.
RATE = "+8%"

# The voice service hangs up now and then. A line is asked for again
# before the video is given up on.
TRIES = 4
RETRY_WAIT_S = 2.0


def resolve_ffmpeg() -> str:
    found = shutil.which("ffmpeg")
    if found:
        return found
    try:
        import imageio_ffmpeg

        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception:
        return "ffmpeg"


def resolve_ffprobe() -> str:
    found = shutil.which("ffprobe")
    if found:
        return found
    return ""


def probe_duration(path: Path) -> float:
    """How long an audio file is, in seconds."""
    ffprobe = resolve_ffprobe()
    if ffprobe:
        result = subprocess.run(
            [
                ffprobe,
                "-v",
                "error",
                "-show_entries",
                "format=duration",
                "-of",
                "default=noprint_wrappers=1:nokey=1",
                str(path),
            ],
            capture_output=True,
            text=True,
            check=False,
        )
        try:
            return float(result.stdout.strip())
        except ValueError:
            pass
    # Without ffprobe the length is read from the file itself.
    try:
        with open(path, "rb") as handle:
            data = handle.read()
        if data[:3] == b"ID3":
            size = 0
            for byte in data[6:10]:
                size = (size << 7) | (byte & 0x7F)
            return size / 1000.0
        # A bare MPEG frame: 1152 samples per frame at 44.1 kHz.
        frames = data.count(b"\xff\xfb")
        return frames * 1152 / 44100.0
    except OSError:
        return 0.0


# The voice says about this many words in a second. A caption that
# cannot be said inside its own scene is noticed before the voice is
# asked for, so the picture and the sound stay together.
WORDS_PER_SECOND = 2.8
# The little pause at the start and at the end of a line.
LINE_PADDING_S = 0.4


def estimate_seconds(text: str) -> float:
    """How long a line takes to say."""
    words = len(text.split())
    return words / WORDS_PER_SECOND + LINE_PADDING_S


def spoken_line(caption: str) -> str:
    """A caption as it should be said."""
    text = str(caption).strip()
    text = re.sub(r"\s+", " ", text)
    if not text:
        return ""
    if text[-1] in "?!.":
        return text
    return text + "."


async def synth(text: str, out_mp3: Path) -> None:
    """Ask the voice service for a line, and try again if it hangs up.

    The service sometimes closes the connection before it sends any
    sound. That is a fault on its side, not in the line, so the line is
    asked for again.
    """
    import edge_tts

    last: Exception | None = None
    for attempt in range(1, TRIES + 1):
        try:
            await edge_tts.Communicate(text, VOICE, rate=RATE).save(str(out_mp3))
            if out_mp3.exists() and out_mp3.stat().st_size > 0:
                return
            last = RuntimeError("the voice service sent nothing")
        except Exception as exc:  # the service closes the line at times
            last = exc
        if attempt < TRIES:
            await asyncio.sleep(RETRY_WAIT_S * attempt)
    raise RuntimeError(f"could not get a voice for {text!r}: {last}")


def build_mix(
    ffmpeg: str,
    video: Path,
    voices: list[tuple[Path, float]],
    output: Path,
) -> None:
    """Put every caption at its own moment and lay the sound under it."""
    args: list[str] = [ffmpeg, "-y", "-i", str(video)]
    for path, _start in voices:
        args += ["-i", str(path)]

    parts: list[str] = []
    labels: list[str] = []
    for index, (_path, start) in enumerate(voices, start=1):
        delay = int(round(start * 1000))
        parts.append(f"[{index}:a]volume=1.0,adelay={delay}|{delay}[v{index}]")
        labels.append(f"[v{index}]")

    # The sound of the video is laid under the voice, not mixed into it.
    parts.append("[0:a]volume=0.30[bed]")
    parts.append(
        "".join(labels)
        + f"amix=inputs={len(labels)}:duration=longest:normalize=0[voicemix]"
    )
    parts.append("[bed][voicemix]amix=inputs=2:duration=longest:normalize=0[a]")

    args += [
        "-filter_complex",
        ";".join(parts),
        "-map",
        "0:v",
        "-map",
        "[a]",
        "-c:v",
        "copy",
        "-c:a",
        "aac",
        "-b:a",
        "160k",
        "-movflags",
        "+faststart",
        str(output),
    ]
    result = subprocess.run(args, capture_output=True, text=True, check=False)
    if result.returncode != 0 or not output.exists():
        raise RuntimeError(f"ffmpeg failed: {result.stderr[-800:]}")


def narrate_folder(name: str, ffmpeg: str) -> int:
    """Give one Veri Short a voice. Returns a problem count."""
    folder = ROOT / name
    video_in = folder / f"{name}.mp4"
    data_json = folder / "data.json"
    if not video_in.exists() or not data_json.exists():
        print(f"[skip] {name} (missing {video_in.name} or data.json)")
        return 0

    data: dict[str, Any] = json.loads(data_json.read_text(encoding="utf-8"))
    scenes = data.get("scenes") or []
    out = folder / f"{name}_voiced.mp4"

    with tempfile.TemporaryDirectory(prefix="vo_") as tmp:
        work = Path(tmp)
        voices: list[tuple[Path, float]] = []
        problems = 0
        for index, scene in enumerate(scenes):
            line = spoken_line(scene.get("caption", ""))
            if not line:
                continue
            target = work / f"line_{index:02d}.mp3"
            start = float(scene.get("start", 0.0))
            span = float(scene.get("end", start)) - start
            expected = estimate_seconds(line)
            if expected > span:
                print(
                    f"  [warn] {name} scene {index + 1}: the line takes about "
                    f"{expected:.1f}s but the scene lasts {span:.1f}s."
                )
                problems += 1
            asyncio.run(synth(line, target))
            duration = probe_duration(target)
            if duration > span + 0.15:
                print(
                    f"  [warn] {name} scene {index + 1}: the voice takes {duration:.1f}s "
                    f"but the scene lasts {span:.1f}s."
                )
                problems += 1
            voices.append((target, start))

        if not voices:
            print(f"[skip] {name} (no caption to speak)")
            return 0

        build_mix(ffmpeg, video_in, voices, out)

    print(f"[ok]  {name} -> {out.name} ({len(voices)} lines)")
    return problems


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    folders = args or FOLDERS
    ffmpeg = resolve_ffmpeg()
    problems = 0
    for name in folders:
        if not (ROOT / name).is_dir():
            print(f"[skip] {name} (no such folder)")
            continue
        problems += narrate_folder(name, ffmpeg)
    if problems:
        print(f"{problems} scene(s) where the voice is longer than the picture.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
