"""Local speech-to-text alignment and ASS subtitle generator.

Uses ``faster-whisper`` with ``word_timestamps=True`` to build high-retention
YouTube Shorts / TikTok style Advanced SubStation Alpha (``.ass``) captions:
centered horizontally and vertically, bold sans-serif, yellow fill, thick black
outline, 1-to-2 word dynamic chunks.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Sequence

from shorts_engine.config import Settings

logger = logging.getLogger(__name__)

# ASS colors are &HAABBGGRR&
_YELLOW_PRIMARY = "&H0000FFFF&"
_WHITE_SECONDARY = "&H00FFFFFF&"
_BLACK_OUTLINE = "&H00000000&"
_SHADOW_COLOR = "&H80000000&"


@dataclass(frozen=True)
class WordTiming:
    """Single word with start/end timestamps in seconds."""

    text: str
    start: float
    end: float


def format_ass_timestamp(seconds: float) -> str:
    """Format seconds as ASS timestamp ``H:MM:SS.cc``."""
    safe = max(0.0, seconds)
    total_centis = round(safe * 100)
    hours, rem = divmod(total_centis, 360_000)
    minutes, rem = divmod(rem, 6_000)
    secs, centis = divmod(rem, 100)
    return f"{hours}:{minutes:02d}:{secs:02d}.{centis:02d}"


def _escape_ass_text(text: str) -> str:
    return (
        text.replace("\\", r"\\")
        .replace("{", r"\{")
        .replace("}", r"\}")
        .replace("\n", " ")
        .strip()
    )


def chunk_words(
    words: Sequence[WordTiming],
    words_per_chunk: int = 2,
) -> list[list[WordTiming]]:
    """Group timed words into short chunks (1-2 words by default)."""
    size = max(1, words_per_chunk)
    chunks: list[list[WordTiming]] = []
    for i in range(0, len(words), size):
        group = list(words[i : i + size])
        if group:
            chunks.append(group)
    return chunks


def build_ass_content(
    words: Sequence[WordTiming],
    font_name: str = "Arial Black",
    font_size: int = 72,
    words_per_chunk: int = 2,
    play_res_x: int = 1080,
    play_res_y: int = 1920,
) -> str:
    """Render an ASS subtitle document with centered, bold yellow Shorts styling."""
    header = (
        "[Script Info]\n"
        "ScriptType: v4.00+\n"
        f"PlayResX: {play_res_x}\n"
        f"PlayResY: {play_res_y}\n"
        "WrapStyle: 2\n"
        "ScaledBorderAndShadow: yes\n"
        "\n"
        "[V4+ Styles]\n"
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, "
        "OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, "
        "ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, "
        "Alignment, MarginL, MarginR, MarginV, Encoding\n"
        f"Style: Shorts,{font_name},{font_size},{_YELLOW_PRIMARY},"
        f"{_WHITE_SECONDARY},{_BLACK_OUTLINE},{_SHADOW_COLOR},"
        "-1,0,0,0,100,100,1,0,1,7,3,5,60,60,60,1\n"
        "\n"
        "[Events]\n"
        "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n"
    )

    lines: list[str] = [header.rstrip("\n")]
    for group in chunk_words(words, words_per_chunk=words_per_chunk):
        start_ts = format_ass_timestamp(group[0].start)
        end_ts = format_ass_timestamp(max(group[-1].end, group[0].start + 0.08))
        text = " ".join(_escape_ass_text(w.text).upper() for w in group)
        if not text:
            continue
        # Subtle pop-in scale animation on each chunk for Shorts retention
        styled_text = r"{\an5\fscx92\fscy92\t(0,80,\fscx100\fscy100)}" + text
        lines.append(f"Dialogue: 0,{start_ts},{end_ts},Shorts,,0,0,0,,{styled_text}")

    return "\n".join(lines) + "\n"


def transcribe_to_ass(
    audio_path: Path,
    output_ass_path: Path,
    settings: Settings,
    model: Any | None = None,
) -> Path:
    """Transcribe audio with faster-whisper and write word-timed ASS subtitles.

    Args:
        audio_path: Input MP3/WAV audio file.
        output_ass_path: Destination ``.ass`` subtitle path.
        settings: Pipeline configuration.
        model: Optional pre-loaded ``WhisperModel`` (useful for testing/reuse).

    Returns:
        Path to the generated ``.ass`` file.
    """
    if model is None:
        from faster_whisper import WhisperModel  # type: ignore[import-untyped]

        logger.info(
            "Loading faster-whisper model=%s device=%s compute_type=%s",
            settings.whisper_model,
            settings.whisper_device,
            settings.whisper_compute_type,
        )
        model = WhisperModel(
            settings.whisper_model,
            device=settings.whisper_device,
            compute_type=settings.whisper_compute_type,
        )

    segments, info = model.transcribe(
        str(audio_path),
        language=settings.whisper_language,
        word_timestamps=True,
        vad_filter=True,
    )
    logger.info(
        "Detected language=%s (p=%.2f)",
        getattr(info, "language", settings.whisper_language),
        getattr(info, "language_probability", 1.0),
    )

    words: list[WordTiming] = []
    for segment in segments:
        seg_words = getattr(segment, "words", None) or []
        for w in seg_words:
            token = w.word.strip()
            if token:
                words.append(
                    WordTiming(text=token, start=float(w.start), end=float(w.end))
                )

    if not words:
        raise RuntimeError(f"faster-whisper produced no word timestamps for {audio_path}")

    ass_content = build_ass_content(
        words=words,
        font_name=settings.subtitle_font,
        font_size=settings.subtitle_font_size,
        words_per_chunk=settings.subtitle_chunk_words,
    )
    output_ass_path.parent.mkdir(parents=True, exist_ok=True)
    output_ass_path.write_text(ass_content, encoding="utf-8")
    logger.info("Wrote %d timed words to %s", len(words), output_ass_path)
    return output_ass_path
