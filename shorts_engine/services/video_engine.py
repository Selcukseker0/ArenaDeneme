"""Raw FFmpeg video rendering engine (no MoviePy).

Applies a subtle continuous Ken Burns pan/zoom (``zoompan``) to each still
image, concatenates all clips to match the exact audio duration, burns in
``.ass`` subtitles via the ``subtitles`` filter with OS-safe path escaping,
and encodes to H.264 (``libx264``, ``yuv420p``, 1080x1920) + AAC.
"""

from __future__ import annotations

import logging
import os
import subprocess
from pathlib import Path
from typing import Sequence

from shorts_engine.config import Settings

logger = logging.getLogger(__name__)


def escape_ffmpeg_filter_path(path: Path) -> str:
    """Escape a filesystem path for use inside an FFmpeg filter argument.

    Handles both Windows (drive colon ``C\\:/...``, backslashes) and POSIX
    (single quotes, colons, commas, brackets) quirks.
    """
    raw = str(path.resolve())
    if os.name == "nt":
        raw = raw.replace("\\", "/")
    else:
        raw = raw.replace("\\", "/")
    # Escape characters significant to FFmpeg's filtergraph option parser.
    raw = raw.replace(":", r"\:")
    raw = raw.replace("'", r"\'")
    raw = raw.replace(",", r"\,")
    raw = raw.replace("[", r"\[")
    raw = raw.replace("]", r"\]")
    return raw


def build_ffmpeg_command(
    images: Sequence[Path],
    audio_path: Path,
    subtitle_path: Path,
    output_path: Path,
    audio_duration: float,
    settings: Settings,
) -> list[str]:
    """Construct the raw FFmpeg CLI command for rendering the Short."""
    if not images:
        raise ValueError("At least one image is required to render a video.")
    if audio_duration <= 0:
        raise ValueError(f"audio_duration must be positive, got {audio_duration}.")

    fps = settings.video_fps
    width = settings.image_width
    height = settings.image_height
    per_image_duration = audio_duration / len(images)
    frames_per_image = max(1, round(per_image_duration * fps))

    cmd: list[str] = [settings.ffmpeg_binary, "-y", "-hide_banner"]
    for img in images:
        cmd.extend(["-i", str(img)])
    cmd.extend(["-i", str(audio_path)])

    filter_parts: list[str] = []
    concat_inputs: list[str] = []

    for idx in range(len(images)):
        # Alternate gentle zoom-in and zoom-out with subtle pan for visual motion.
        if idx % 2 == 0:
            z_expr = "min(zoom+0.0008,1.12)"
            x_expr = "iw/2-(iw/zoom/2)"
            y_expr = "ih/2-(ih/zoom/2)"
        else:
            z_expr = f"if(eq(on,1),1.12,max(1.0,zoom-0.0008))"
            x_expr = "iw/2-(iw/zoom/2)"
            y_expr = "ih/2-(ih/zoom/2)"

        # Upscale slightly before zoompan to keep pans smooth and avoid jitter.
        part = (
            f"[{idx}:v]"
            f"scale={width * 2}:{height * 2}:force_original_aspect_ratio=increase,"
            f"crop={width * 2}:{height * 2},"
            f"zoompan=z='{z_expr}':x='{x_expr}':y='{y_expr}':"
            f"d={frames_per_image}:s={width}x{height}:fps={fps},"
            f"setsar=1,format=yuv420p"
            f"[v{idx}]"
        )
        filter_parts.append(part)
        concat_inputs.append(f"[v{idx}]")

    sub_escaped = escape_ffmpeg_filter_path(subtitle_path)
    sub_opts = f"filename='{sub_escaped}'"
    if settings.subtitle_fonts_dir:
        fonts_escaped = escape_ffmpeg_filter_path(Path(settings.subtitle_fonts_dir))
        sub_opts += f":fontsdir='{fonts_escaped}'"

    filter_parts.append(
        f"{''.join(concat_inputs)}concat=n={len(images)}:v=1:a=0,"
        f"subtitles={sub_opts},scale=out_range=tv,format=yuv420p[vout]"
    )

    audio_index = len(images)
    cmd.extend(
        [
            "-filter_complex",
            ";".join(filter_parts),
            "-map",
            "[vout]",
            "-map",
            f"{audio_index}:a",
            "-c:v",
            "libx264",
            "-preset",
            settings.video_preset,
            "-crf",
            str(settings.video_crf),
            "-pix_fmt",
            "yuv420p",
            "-r",
            str(fps),
            "-c:a",
            "aac",
            "-b:a",
            settings.audio_bitrate,
            "-shortest",
            "-movflags",
            "+faststart",
            str(output_path),
        ]
    )
    return cmd


def render_video(
    images: Sequence[Path],
    audio_path: Path,
    subtitle_path: Path,
    output_path: Path,
    audio_duration: float,
    settings: Settings,
) -> Path:
    """Execute FFmpeg to render the final 9:16 vertical Short."""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    cmd = build_ffmpeg_command(
        images=images,
        audio_path=audio_path,
        subtitle_path=subtitle_path,
        output_path=output_path,
        audio_duration=audio_duration,
        settings=settings,
    )
    logger.info("Rendering video with FFmpeg -> %s", output_path)
    logger.debug("FFmpeg command: %s", " ".join(cmd))

    completed = subprocess.run(cmd, capture_output=True, text=True)
    if completed.returncode != 0:
        raise RuntimeError(
            f"FFmpeg failed with exit code {completed.returncode}:\n{completed.stderr[-2000:]}"
        )

    if not output_path.is_file() or output_path.stat().st_size == 0:
        raise RuntimeError(f"FFmpeg produced an empty or missing output: {output_path}")

    logger.info("Render complete: %s (%d bytes)", output_path, output_path.stat().st_size)
    return output_path
