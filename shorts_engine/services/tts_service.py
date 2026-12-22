"""Asynchronous Text-to-Speech synthesis using edge-tts."""

from __future__ import annotations

import logging
import subprocess
from pathlib import Path

import edge_tts

from shorts_engine.config import Settings

logger = logging.getLogger(__name__)


def probe_audio_duration(audio_path: Path, ffprobe_binary: str = "ffprobe") -> float:
    """Return the exact duration of an audio file in seconds.

    Tries ``ffprobe`` first and falls back to PyAV (bundled with faster-whisper)
    when ``ffprobe`` is not installed on the host.
    """
    cmd = [
        ffprobe_binary,
        "-v",
        "error",
        "-show_entries",
        "format=duration",
        "-of",
        "default=noprint_wrappers=1:nokey=1",
        str(audio_path),
    ]
    try:
        completed = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            check=True,
        )
        duration = float(completed.stdout.strip())
        if duration > 0:
            return duration
    except (FileNotFoundError, subprocess.SubprocessError, ValueError) as exc:
        logger.debug("ffprobe unavailable or failed (%s); falling back to PyAV.", exc)

    import av  # type: ignore[import-untyped]

    with av.open(str(audio_path)) as container:
        if container.duration is not None:
            return float(container.duration) / float(av.time_base)
        for stream in container.streams.audio:
            if stream.duration is not None and stream.time_base is not None:
                return float(stream.duration * stream.time_base)
    raise RuntimeError(f"Could not determine duration for audio file: {audio_path}")


async def synthesize_speech(
    script: str,
    output_path: Path,
    settings: Settings,
) -> float:
    """Convert narration script to an MP3 file and return its duration in seconds.

    Args:
        script: Plain spoken narration text.
        output_path: Destination MP3 path.
        settings: Pipeline configuration.

    Returns:
        Exact audio duration in seconds.
    """
    clean_text = " ".join(script.split())
    if not clean_text:
        raise ValueError("Cannot synthesize empty narration script.")

    output_path.parent.mkdir(parents=True, exist_ok=True)
    logger.info("Synthesizing TTS with voice=%s -> %s", settings.tts_voice, output_path)

    communicate = edge_tts.Communicate(
        text=clean_text,
        voice=settings.tts_voice,
        rate=settings.tts_rate,
        pitch=settings.tts_pitch,
    )
    await communicate.save(str(output_path))

    if not output_path.is_file() or output_path.stat().st_size == 0:
        raise RuntimeError(f"TTS produced an empty or missing file: {output_path}")

    duration = probe_audio_duration(output_path, settings.ffprobe_binary)
    logger.info("TTS complete: %.2f s (%d bytes)", duration, output_path.stat().st_size)
    return duration
