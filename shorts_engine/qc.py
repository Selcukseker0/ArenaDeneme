"""Look at a finished video before it goes on a channel.

Rendering and uploading are two different kinds of work. Rendering
produces a file; uploading puts it in front of strangers, where a
mistake cannot be taken back without leaving a scar. So the file is
read once more, here, and only a file that passes goes up.

What is checked:

* the shape of the picture (a Short is vertical, 1080x1920);
* the length of the video (too short is over before it starts, too long
  is over before it ends);
* the sound track (it must exist, it must be AAC, it must not be
  silent);
* the voice, when the pack asked for one.

A pack that declares spoken lines must end up with spoken lines. If the
voice could not be produced, the video is not published as it is: the
pack asked for a voice, and a pack without its voice is a different
video than the one that was approved.
"""

from __future__ import annotations

import json
import logging
import re
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

# The shape of a Short. The canvas videos are drawn at a smaller size
# and the quiz videos at a larger one; both are nine by sixteen.
EXPECTED_WIDTH = 1080
EXPECTED_HEIGHT = 1920
CANVAS_WIDTH = 720
CANVAS_HEIGHT = 1280
EXPECTED_FPS = 30
# A canvas animation is drawn at sixty frames a second; a quiz is at
# thirty. Both are a Short.
ALLOWED_FPS = (30, 60)

# The length that holds a viewer.
MIN_DURATION_S = 24.0
MAX_DURATION_S = 55.0

# The sound must be there and must be audible. A format that only has
# sound effects between the words of the screen is quieter.
MIN_MEAN_VOLUME_DB = -38.0
MIN_MEAN_VOLUME_DB_QUIET = -45.0
REQUIRED_SAMPLE_RATE = 44100
REQUIRED_AUDIO_CODEC = "aac"

# The file that records what the voice did.
VOICE_SIDECAR_SUFFIX = ".voice.json"

# How fast each voice reads, and how much silence comes with every line.
# The Turkish voice is slower than the English one.
VOICE_PACE = {
    "tr": (0.9, 2.8),
    "en": (0.9, 3.6),
}


@dataclass
class VideoProblem:
    """One thing that is wrong with a finished video."""

    level: str
    message: str

    def __str__(self) -> str:
        return f"[{self.level}] {self.message}"


@dataclass
class VideoReport:
    """Everything that is known about a finished video."""

    path: str
    duration_s: float = 0.0
    width: int = 0
    height: int = 0
    fps: float = 0.0
    has_audio: bool = False
    audio_codec: str = ""
    sample_rate: int = 0
    mean_volume_db: float | None = None
    narrated: bool = False
    # The pairs of spoken lines that are heard at the same time.
    voice_overlaps: list[str] = field(default_factory=list)
    problems: list[VideoProblem] = field(default_factory=list)

    @property
    def errors(self) -> list[VideoProblem]:
        return [p for p in self.problems if p.level == "error"]

    @property
    def ok(self) -> bool:
        return not self.errors

    def summary(self) -> str:
        sound = "ses yok" if not self.has_audio else f"{self.audio_codec} {self.sample_rate} Hz"
        return (
            f"{Path(self.path).name}: {self.duration_s:.1f}s, {self.width}x{self.height} "
            f"@{self.fps:.0f}fps, {sound}"
            + (", seslendirme var" if self.narrated else "")
        )


def _run(binary: str, args: list[str]) -> subprocess.CompletedProcess[str]:
    """Run a tool, and survive it not being there."""
    try:
        return subprocess.run(
            [binary, *args],
            capture_output=True,
            text=True,
            check=False,
        )
    except (FileNotFoundError, PermissionError, OSError) as exc:
        logger.warning("The tool %s could not be run: %s", binary, exc)
        return subprocess.CompletedProcess(args=[binary, *args], returncode=127, stdout="", stderr=str(exc))


def _probe_with_ffprobe(path: Path, ffprobe_binary: str) -> dict[str, Any]:
    """Read what the container says about the file."""
    result = _run(
        ffprobe_binary,
        [
            "-v",
            "error",
            "-show_entries",
            "format=duration",
            "-show_entries",
            "stream=index,codec_type,codec_name,width,height,r_frame_rate,sample_rate",
            "-of",
            "json",
            str(path),
        ],
    )
    if result.returncode != 0:
        return {}
    try:
        return json.loads(result.stdout or "{}")
    except json.JSONDecodeError:
        return {}


def _probe_with_ffmpeg(path: Path, ffmpeg_binary: str) -> dict[str, Any]:
    """Read the same facts without ffprobe.

    Not every machine has ffprobe next to ffmpeg. ffmpeg prints the
    same lines on its own, so the gate never has to be switched off just
    because a tool is missing.
    """
    result = _run(ffmpeg_binary, ["-i", str(path)])
    text = result.stderr or ""

    duration = 0.0
    match = re.search(r"Duration:\s*(\d+):(\d+):(\d+\.?\d*)", text)
    if match:
        hours, minutes, seconds = match.groups()
        duration = int(hours) * 3600 + int(minutes) * 60 + float(seconds)

    streams: list[dict[str, Any]] = []
    for line in text.splitlines():
        line = line.strip()
        if not line.startswith("Stream #"):
            continue
        kind = "video" if "Video:" in line else ("audio" if "Audio:" in line else "")
        if not kind:
            continue
        stream: dict[str, Any] = {"codec_type": kind}
        if kind == "video":
            size = re.search(r"(\d{2,5})x(\d{2,5})", line)
            if size:
                stream["width"] = int(size.group(1))
                stream["height"] = int(size.group(2))
            rate = re.search(r"(\d+(?:\.\d+)?)\s*fps", line)
            if rate:
                stream["r_frame_rate"] = f"{rate.group(1)}/1"
            codec = re.search(r"Video:\s*([A-Za-z0-9_]+)", line)
            if codec:
                stream["codec_name"] = codec.group(1)
        else:
            codec = re.search(r"Audio:\s*([A-Za-z0-9_]+)", line)
            if codec:
                stream["codec_name"] = codec.group(1)
            rate = re.search(r"(\d+)\s*Hz", line)
            if rate:
                stream["sample_rate"] = rate.group(1)
        streams.append(stream)

    return {"streams": streams, "format": {"duration": str(duration)}}


def _probe(path: Path, ffprobe_binary: str, ffmpeg_binary: str = "") -> dict[str, Any]:
    """Read what the container says about the file."""
    if ffprobe_binary and Path(ffprobe_binary).name == "ffprobe":
        data = _probe_with_ffprobe(path, ffprobe_binary)
        if data:
            return data
    if ffmpeg_binary:
        return _probe_with_ffmpeg(path, ffmpeg_binary)
    return {}


def _mean_volume(path: Path, ffmpeg_binary: str) -> float | None:
    """How loud the sound track is on average, in decibels."""
    result = _run(
        ffmpeg_binary,
        ["-i", str(path), "-af", "volumedetect", "-f", "null", "-"],
    )
    match = re.search(r"mean_volume:\s*(-?[\d.]+) dB", result.stderr or "")
    if match:
        return float(match.group(1))
    return None


def _voice_sidecar(path: Path) -> Path:
    return path.with_suffix(VOICE_SIDECAR_SUFFIX)


def inspect_video(
    path: Path,
    ffmpeg_binary: str,
    ffprobe_binary: str = "",
    min_duration_s: float = MIN_DURATION_S,
    max_duration_s: float = MAX_DURATION_S,
    min_mean_volume_db: float = MIN_MEAN_VOLUME_DB,
    expected_duration_s: float | None = None,
) -> VideoReport:
    """Read a finished video and say what is wrong with it."""
    report = VideoReport(path=path.as_posix())

    if not path.exists():
        report.problems.append(VideoProblem("error", "The video was not rendered."))
        return report
    if path.stat().st_size == 0:
        report.problems.append(VideoProblem("error", "The video file is empty."))
        return report

    data = _probe(path, ffprobe_binary, ffmpeg_binary)
    if not data:
        report.problems.append(
            VideoProblem("error", "The video could not be read; it may be damaged.")
        )
        return report

    streams = data.get("streams", [])
    video_streams = [s for s in streams if s.get("codec_type") == "video"]
    audio_streams = [s for s in streams if s.get("codec_type") == "audio"]

    if not video_streams:
        report.problems.append(VideoProblem("error", "The video has no picture."))
        return report

    stream = video_streams[0]
    report.width = int(stream.get("width") or 0)
    report.height = int(stream.get("height") or 0)
    rate = str(stream.get("r_frame_rate") or "0/1")
    if "/" in rate:
        num, den = rate.split("/", 1)
        try:
            report.fps = (float(num) / float(den)) if float(den) else 0.0
        except ValueError:
            report.fps = 0.0

    try:
        report.duration_s = float(data.get("format", {}).get("duration") or 0.0)
    except (TypeError, ValueError):
        report.duration_s = 0.0

    expected_shapes = {
        (EXPECTED_WIDTH, EXPECTED_HEIGHT),
        (CANVAS_WIDTH, CANVAS_HEIGHT),
    }
    if (report.width, report.height) not in expected_shapes:
        report.problems.append(
            VideoProblem(
                "error",
                f"The picture is {report.width}x{report.height}; a Short must be "
                f"{EXPECTED_WIDTH}x{EXPECTED_HEIGHT} or {CANVAS_WIDTH}x{CANVAS_HEIGHT}.",
            )
        )
    if report.fps and not any(abs(report.fps - fps) <= 1 for fps in ALLOWED_FPS):
        report.problems.append(
            VideoProblem(
                "error",
                f"The picture runs at {report.fps:.0f} fps; a Short runs at "
                + " or ".join(str(fps) for fps in ALLOWED_FPS)
                + ".",
            )
        )
    if expected_duration_s is not None and report.duration_s > 0:
        # The drawing says how long the video is. If the file is shorter
        # than that, the picture was played back too fast.
        if abs(report.duration_s - expected_duration_s) > 0.6:
            report.problems.append(
                VideoProblem(
                    "error",
                    f"The video is {report.duration_s:.1f}s long but the drawing "
                    f"lasts {expected_duration_s:.1f}s; it would be shown too fast.",
                )
            )
    if report.duration_s < min_duration_s:
        report.problems.append(
            VideoProblem(
                "error",
                f"The video is {report.duration_s:.1f}s long; under {min_duration_s:.0f}s "
                "it is over before the question is read.",
            )
        )
    if report.duration_s > max_duration_s:
        report.problems.append(
            VideoProblem(
                "error",
                f"The video is {report.duration_s:.1f}s long; over {max_duration_s:.0f}s "
                "it is over before the end.",
            )
        )

    if not audio_streams:
        report.problems.append(VideoProblem("error", "The video has no sound track."))
    else:
        audio = audio_streams[0]
        report.has_audio = True
        report.audio_codec = str(audio.get("codec_name") or "")
        report.sample_rate = int(audio.get("sample_rate") or 0)
        if report.audio_codec and report.audio_codec != REQUIRED_AUDIO_CODEC:
            report.problems.append(
                VideoProblem(
                    "error",
                    f"The sound is {report.audio_codec}; it must be {REQUIRED_AUDIO_CODEC}.",
                )
            )
        if report.sample_rate and report.sample_rate != REQUIRED_SAMPLE_RATE:
            report.problems.append(
                VideoProblem(
                    "error",
                    f"The sound runs at {report.sample_rate} Hz; it must be {REQUIRED_SAMPLE_RATE} Hz.",
                )
            )
        report.mean_volume_db = _mean_volume(path, ffmpeg_binary)
        if report.mean_volume_db is None:
            report.problems.append(
                VideoProblem("warning", "The loudness of the sound track could not be measured.")
            )
        elif report.mean_volume_db < min_mean_volume_db:
            report.problems.append(
                VideoProblem(
                    "error",
                    f"The sound is almost silent ({report.mean_volume_db:.1f} dB); "
                    "the viewer would hear nothing.",
                )
            )

    sidecar = _voice_sidecar(path)
    if sidecar.exists():
        try:
            voice = json.loads(sidecar.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            voice = {}
        report.narrated = bool(voice.get("narrated"))
        if voice.get("failed"):
            report.problems.append(
                VideoProblem(
                    "error",
                    f"The voice could not be produced: {voice.get('reason') or 'unknown reason'}.",
                )
            )
        report.voice_overlaps = _voice_overlaps(voice)
        report.voice_overlaps.extend(_voice_cut_off(voice))
        for problem in report.voice_overlaps:
            report.problems.append(VideoProblem("error", problem))

    return report


def _voice_overlaps(voice: dict) -> list[str]:
    """The spoken lines that are heard at the same time.

    Two voices at once are heard as one garbled voice, so a video with
    such a moment in it is not ready to be published.
    """
    lines = voice.get("lines")
    if not isinstance(lines, list):
        return []

    timed = []
    for line in lines:
        if not isinstance(line, dict):
            continue
        try:
            duration = float(line.get("duration_s", 0.0))
            start = float(line.get("start_s", 0.0))
        except (TypeError, ValueError):
            continue
        if duration > 0:
            timed.append((start, duration, str(line.get("kind", "?"))))

    timed.sort()
    overlaps: list[str] = []
    for (start_a, duration_a, kind_a), (start_b, _, kind_b) in zip(timed, timed[1:]):
        if start_b < start_a + duration_a - 0.05:
            overlaps.append(
                f"The {kind_a} line and the {kind_b} line are spoken at the same time."
            )
    return overlaps


def _voice_cut_off(voice: dict) -> list[str]:
    """The spoken lines that are shorter than the words in them.

    A line that was cut off in the middle is heard as a half sentence.
    """
    lines = voice.get("lines")
    if not isinstance(lines, list):
        return []

    language = str(voice.get("language") or "tr").lower() or "tr"
    padding, rate = VOICE_PACE.get(language, VOICE_PACE["tr"])
    cut: list[str] = []
    for line in lines:
        if not isinstance(line, dict):
            continue
        try:
            duration = float(line.get("duration_s", 0.0))
        except (TypeError, ValueError):
            continue
        text = str(line.get("text", ""))
        expected = padding + len(text.split()) / rate
        if duration > 0 and expected > 2.0 and len(text.split()) >= 5 and duration < expected * 0.45:
            cut.append(
                f"The {line.get('kind', '?')} line was cut off "
                f"({duration:.1f}s for {len(text.split())} words)."
            )
    return cut


def check_video(
    path: Path,
    ffmpeg_binary: str,
    ffprobe_binary: str = "",
    expect_narration: bool = False,
    min_duration_s: float = MIN_DURATION_S,
    max_duration_s: float = MAX_DURATION_S,
    min_mean_volume_db: float = MIN_MEAN_VOLUME_DB,
    expected_duration_s: float | None = None,
) -> VideoReport:
    """Read a finished video and check it against the rules of the channel.

    The rules are not the same for every format. A quiz is a question
    with an answer and needs thirty seconds and a voice; a chat story is
    a conversation and needs fifteen seconds of text and a little sound.
    """
    report = inspect_video(
        path,
        ffmpeg_binary,
        ffprobe_binary,
        min_duration_s=min_duration_s,
        max_duration_s=max_duration_s,
        min_mean_volume_db=min_mean_volume_db,
        expected_duration_s=expected_duration_s,
    )
    sidecar = _voice_sidecar(path)
    if expect_narration and not report.narrated:
        if sidecar.exists():
            report.problems.append(
                VideoProblem("error", "The pack asked for a voice, and the video has none.")
            )
        else:
            report.problems.append(
                VideoProblem(
                    "error",
                    "The pack asked for a voice, and the video was never given one.",
                )
            )
    return report
