"""Asynchronous Text-to-Speech synthesis using edge-tts."""

from __future__ import annotations

import asyncio
import logging
import subprocess
from pathlib import Path

import edge_tts

from shorts_engine.config import Settings

# The voice service closes the connection without warning now and then.
# The line is asked for again a few times before the failure is accepted.
TTS_ATTEMPTS = 4
TTS_RETRY_WAIT_S = 6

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


def trim_silence(
    audio_path: Path,
    ffmpeg_binary: str = "ffmpeg",
) -> float:
    """Cut the silence at the start and the end of a spoken file.

    The voice service sends the line with a pause before it and a pause
    after it. Left in, every line is three seconds longer than the
    words in it, and a video written to those timings is far too long
    and its lines talk over each other.

    The file is trimmed in place. When the trim cannot be done the file
    is left as it is: a longer line is better than no line at all.

    Returns the duration of the trimmed file.
    """
    # Only the silence at the two ends is cut. The filter that removes
    # the silence at the end also eats the first pause it finds inside
    # the speech, and a line that is cut off in the middle is worse than
    # a line with a pause in it. Turning the sound around and back
    # again cuts the last silence without touching the ones between the
    # words.
    filter_chain = (
        "silenceremove=start_periods=1:start_duration=0.05:start_threshold=-50dB"
        ":start_silence=0.02:detection=rms,"
        "areverse,"
        "silenceremove=start_periods=1:start_duration=0.05:start_threshold=-50dB"
        ":start_silence=0.02:detection=rms,"
        "areverse"
    )
    trimmed = audio_path.with_name(f"{audio_path.stem}_trim{_audio_suffix(audio_path)}")
    command = [
        ffmpeg_binary,
        "-y",
        "-i",
        str(audio_path),
        "-af",
        filter_chain,
        "-c:a",
        "libmp3lame",
        "-b:a",
        "48k",
        str(trimmed),
    ]
    try:
        result = subprocess.run(command, capture_output=True, text=True, check=False)
    except OSError as exc:
        logger.warning("Could not trim the silence: %s", exc)
        return probe_audio_duration(audio_path)

    if result.returncode != 0 or not trimmed.is_file() or trimmed.stat().st_size == 0:
        logger.warning("Could not trim the silence, the line keeps its pauses.")
        trimmed.unlink(missing_ok=True)
        return probe_audio_duration(audio_path)

    original = probe_audio_duration(audio_path)
    new = probe_audio_duration(trimmed)
    if new <= 0 or new >= original:
        # Nothing was silence, so nothing is gained by trimming.
        trimmed.unlink(missing_ok=True)
        return original

    trimmed.replace(audio_path)
    logger.info("Trimmed %.2fs of silence: %.2fs -> %.2fs", original - new, original, new)
    return new


def _audio_suffix(path: Path) -> str:
    return path.suffix or ".mp3"


async def synthesize_speech(
    script: str,
    output_path: Path,
    settings: Settings,
    attempts: int = TTS_ATTEMPTS,
) -> float:
    """Convert narration script to an MP3 file and return its duration in seconds.

    The voice service closes the connection now and then, without any
    warning. A single try would cost the whole video, so the line is
    asked for again a few times before the failure is accepted.

    Args:
        script: Plain spoken narration text.
        output_path: Destination MP3 path.
        settings: Pipeline configuration.
        attempts: How many times the voice service is asked.

    Returns:
        Exact audio duration in seconds.
    """
    clean_text = " ".join(script.split())
    if not clean_text:
        raise ValueError("Cannot synthesize empty narration script.")

    output_path.parent.mkdir(parents=True, exist_ok=True)

    last_error: Exception | None = None
    for attempt in range(1, max(1, attempts) + 1):
        try:
            logger.info(
                "Synthesizing TTS with voice=%s -> %s (attempt %d)",
                settings.tts_voice,
                output_path,
                attempt,
            )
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
            duration = trim_silence(output_path, settings.ffmpeg_binary)
            logger.info(
                "TTS complete: %.2f s (%d bytes)", duration, output_path.stat().st_size
            )
            return duration
        except Exception as exc:  # noqa: BLE001 - the voice service fails in many ways
            last_error = exc
            output_path.unlink(missing_ok=True)
            if attempt >= max(1, attempts):
                break
            logger.warning(
                "The voice service failed (%s); asking again in %ds.",
                exc,
                TTS_RETRY_WAIT_S,
            )
            await asyncio.sleep(TTS_RETRY_WAIT_S)

    raise RuntimeError(
        f"The voice could not be produced after {attempts} attempts: {last_error}"
    ) from last_error
