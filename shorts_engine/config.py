"""Configuration management for the shorts_engine pipeline.

Loads settings from environment variables (and an optional `.env` file) with
sensible defaults tuned for zero-cost headless execution.
"""

from __future__ import annotations

import os
import shutil
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

from dotenv import load_dotenv

BASE_DIR: Path = Path(__file__).resolve().parent
PROJECT_ROOT: Path = BASE_DIR.parent

PrivacyStatus = Literal["public", "private", "unlisted"]


def _env_bool(name: str, default: bool) -> bool:
    raw = os.getenv(name)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


def _env_int(name: str, default: int) -> int:
    raw = os.getenv(name)
    if raw is None or not raw.strip():
        return default
    return int(raw.strip())


def _env_float(name: str, default: float) -> float:
    raw = os.getenv(name)
    if raw is None or not raw.strip():
        return default
    return float(raw.strip())


def resolve_ffmpeg_binary() -> str:
    """Return the path to the ffmpeg executable."""
    configured = os.getenv("FFMPEG_BINARY")
    if configured:
        return configured
    found = shutil.which("ffmpeg")
    if found:
        return found
    try:
        import imageio_ffmpeg  # type: ignore[import-untyped]

        return str(imageio_ffmpeg.get_ffmpeg_exe())
    except ImportError:
        return "ffmpeg"


def resolve_ffprobe_binary() -> str:
    """Return the path to the ffprobe executable."""
    configured = os.getenv("FFPROBE_BINARY")
    if configured:
        return configured
    found = shutil.which("ffprobe")
    if found:
        return found
    return "ffprobe"


@dataclass(frozen=True)
class Settings:
    """Immutable runtime settings for the pipeline."""

    # Paths
    work_dir: Path = field(default_factory=lambda: BASE_DIR / "workspace")
    output_dir: Path = field(default_factory=lambda: BASE_DIR / "output")
    token_path: Path = field(default_factory=lambda: BASE_DIR / "token.json")
    client_secrets_path: Path = field(
        default_factory=lambda: BASE_DIR / "client_secrets.json"
    )

    # LLM (Google GenAI)
    gemini_api_key: str = ""
    gemini_model: str = "gemini-3.5-flash-lite"
    gemini_thinking_level: str = "MINIMAL"
    content_language: str = "tr"
    content_niche: str = (
        "karanlık tarih, paradokslar, bilim gizemleri ve şaşırtıcı gerçekler"
    )
    image_count: int = 5

    # TTS (edge-tts)
    tts_voice: str = "tr-TR-AhmetNeural"
    tts_rate: str = "+0%"
    tts_pitch: str = "+0Hz"

    # ASR / Alignment (faster-whisper)
    whisper_model: str = "small"
    whisper_device: str = "cpu"
    whisper_compute_type: str = "int8"
    whisper_language: str | None = "tr"
    subtitle_font: str = "Arial Black"
    subtitle_font_size: int = 72
    subtitle_chunk_words: int = 2
    subtitle_fonts_dir: str | None = None

    # Image generation (Pollinations.ai)
    pollinations_api_key: str = ""
    pollinations_model: str = "flux"
    pollinations_classic_url: str = "https://image.pollinations.ai/prompt"
    pollinations_gen_url: str = "https://gen.pollinations.ai/image"
    pollinations_classic_min_interval_s: float = 45.0
    pollinations_timeout_s: float = 90.0
    image_width: int = 1080
    image_height: int = 1920

    # Video rendering (raw FFmpeg)
    ffmpeg_binary: str = field(default_factory=resolve_ffmpeg_binary)
    ffprobe_binary: str = field(default_factory=resolve_ffprobe_binary)
    video_fps: int = 30
    video_crf: int = 20
    video_preset: str = "medium"
    audio_bitrate: str = "192k"

    # YouTube Data API v3
    youtube_privacy_status: PrivacyStatus = "private"
    youtube_category_id: str = "27"  # Education
    youtube_default_language: str = "tr"
    youtube_made_for_kids: bool = False
    youtube_contains_synthetic_media: bool = True

    # Pipeline behavior
    cleanup_after_upload: bool = True
    retry_attempts: int = 3
    retry_min_wait_s: float = 2.0
    retry_max_wait_s: float = 20.0


def load_settings(env_file: Path | None = None) -> Settings:
    """Load settings from `.env` and process environment variables."""
    target = env_file or (BASE_DIR / ".env")
    if target.is_file():
        load_dotenv(target, override=False)
    else:
        root_env = PROJECT_ROOT / ".env"
        if root_env.is_file():
            load_dotenv(root_env, override=False)

    privacy_raw = os.getenv("YOUTUBE_PRIVACY_STATUS", "private").strip().lower()
    if privacy_raw not in {"public", "private", "unlisted"}:
        raise ValueError(
            f"Invalid YOUTUBE_PRIVACY_STATUS={privacy_raw!r}; "
            "expected 'public', 'private', or 'unlisted'."
        )
    privacy: PrivacyStatus = privacy_raw  # type: ignore[assignment]

    whisper_lang = os.getenv("WHISPER_LANGUAGE", "tr").strip()

    return Settings(
        work_dir=Path(os.getenv("WORK_DIR", str(BASE_DIR / "workspace"))),
        output_dir=Path(os.getenv("OUTPUT_DIR", str(BASE_DIR / "output"))),
        token_path=Path(os.getenv("YOUTUBE_TOKEN_PATH", str(BASE_DIR / "token.json"))),
        client_secrets_path=Path(
            os.getenv(
                "YOUTUBE_CLIENT_SECRETS_PATH",
                str(BASE_DIR / "client_secrets.json"),
            )
        ),
        gemini_api_key=os.getenv("GEMINI_API_KEY", "").strip(),
        gemini_model=os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite").strip(),
        gemini_thinking_level=os.getenv("GEMINI_THINKING_LEVEL", "MINIMAL").strip(),
        content_language=os.getenv("CONTENT_LANGUAGE", "tr").strip(),
        content_niche=os.getenv(
            "CONTENT_NICHE",
            "karanlık tarih, paradokslar, bilim gizemleri ve şaşırtıcı gerçekler",
        ).strip(),
        image_count=_env_int("IMAGE_COUNT", 5),
        tts_voice=os.getenv("TTS_VOICE", "tr-TR-AhmetNeural").strip(),
        tts_rate=os.getenv("TTS_RATE", "+0%").strip(),
        tts_pitch=os.getenv("TTS_PITCH", "+0Hz").strip(),
        whisper_model=os.getenv("WHISPER_MODEL", "small").strip(),
        whisper_device=os.getenv("WHISPER_DEVICE", "cpu").strip(),
        whisper_compute_type=os.getenv("WHISPER_COMPUTE_TYPE", "int8").strip(),
        whisper_language=whisper_lang if whisper_lang else None,
        subtitle_font=os.getenv("SUBTITLE_FONT", "Arial Black").strip(),
        subtitle_font_size=_env_int("SUBTITLE_FONT_SIZE", 72),
        subtitle_chunk_words=_env_int("SUBTITLE_CHUNK_WORDS", 2),
        subtitle_fonts_dir=os.getenv("SUBTITLE_FONTS_DIR") or None,
        pollinations_api_key=os.getenv("POLLINATIONS_API_KEY", "").strip(),
        pollinations_model=os.getenv("POLLINATIONS_MODEL", "flux").strip(),
        pollinations_classic_url=os.getenv(
            "POLLINATIONS_CLASSIC_URL",
            "https://image.pollinations.ai/prompt",
        ).strip(),
        pollinations_gen_url=os.getenv(
            "POLLINATIONS_GEN_URL",
            "https://gen.pollinations.ai/image",
        ).strip(),
        pollinations_classic_min_interval_s=_env_float(
            "POLLINATIONS_CLASSIC_MIN_INTERVAL_S", 45.0
        ),
        pollinations_timeout_s=_env_float("POLLINATIONS_TIMEOUT_S", 90.0),
        image_width=_env_int("IMAGE_WIDTH", 1080),
        image_height=_env_int("IMAGE_HEIGHT", 1920),
        ffmpeg_binary=resolve_ffmpeg_binary(),
        ffprobe_binary=resolve_ffprobe_binary(),
        video_fps=_env_int("VIDEO_FPS", 30),
        video_crf=_env_int("VIDEO_CRF", 20),
        video_preset=os.getenv("VIDEO_PRESET", "medium").strip(),
        audio_bitrate=os.getenv("AUDIO_BITRATE", "192k").strip(),
        youtube_privacy_status=privacy,
        youtube_category_id=os.getenv("YOUTUBE_CATEGORY_ID", "27").strip(),
        youtube_default_language=os.getenv("YOUTUBE_DEFAULT_LANGUAGE", "tr").strip(),
        youtube_made_for_kids=_env_bool("YOUTUBE_MADE_FOR_KIDS", False),
        youtube_contains_synthetic_media=_env_bool(
            "YOUTUBE_CONTAINS_SYNTHETIC_MEDIA", True
        ),
        cleanup_after_upload=_env_bool("CLEANUP_AFTER_UPLOAD", True),
        retry_attempts=_env_int("RETRY_ATTEMPTS", 3),
        retry_min_wait_s=_env_float("RETRY_MIN_WAIT_S", 2.0),
        retry_max_wait_s=_env_float("RETRY_MAX_WAIT_S", 20.0),
    )
