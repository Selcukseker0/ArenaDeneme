"""Main orchestration pipeline for autonomous Shorts creation and upload."""

from __future__ import annotations

import argparse
import asyncio
import logging
import shutil
import sys
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from tenacity import Retrying, stop_after_attempt, wait_exponential

from shorts_engine.config import Settings, load_settings
from shorts_engine.services.image_service import fetch_images
from shorts_engine.services.llm_service import ShortContent, generate_short_content
from shorts_engine.services.transcriber import transcribe_to_ass
from shorts_engine.services.tts_service import synthesize_speech
from shorts_engine.services.video_engine import render_video
from shorts_engine.services.youtube_client import upload_video

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class PipelineResult:
    """Outcome summary returned after a pipeline run."""

    run_id: str
    content: ShortContent
    video_path: Path
    duration_s: float
    youtube_video_id: str | None


def _run_with_retry(settings: Settings, label: str, fn: Any, *args: Any, **kwargs: Any) -> Any:
    retryer = Retrying(
        reraise=True,
        stop=stop_after_attempt(max(1, settings.retry_attempts)),
        wait=wait_exponential(
            min=settings.retry_min_wait_s,
            max=settings.retry_max_wait_s,
        ),
    )
    for attempt in retryer:
        with attempt:
            logger.info("[%s] attempt %d/%d", label, attempt.retry_state.attempt_number, settings.retry_attempts)
            return fn(*args, **kwargs)
    raise RuntimeError(f"Unreachable retry state in {label}")


def cleanup_workspace(run_dir: Path) -> None:
    """Remove temporary audio, image frames, and ASS subtitle files."""
    if run_dir.exists():
        shutil.rmtree(run_dir, ignore_errors=True)
        logger.info("Cleaned up temporary workspace: %s", run_dir)


def run_pipeline(
    settings: Settings | None = None,
    *,
    topic_hint: str | None = None,
    skip_upload: bool = False,
) -> PipelineResult:
    """Execute the full end-to-end Shorts generation pipeline."""
    cfg = settings or load_settings()
    run_id = uuid.uuid4().hex[:10]
    run_dir = cfg.work_dir / run_id
    run_dir.mkdir(parents=True, exist_ok=True)
    cfg.output_dir.mkdir(parents=True, exist_ok=True)

    audio_path = run_dir / "audio.mp3"
    ass_path = run_dir / "subtitles.ass"
    images_dir = run_dir / "images"
    video_path = cfg.output_dir / f"short_{run_id}.mp4"

    logger.info("Starting shorts_engine pipeline run_id=%s", run_id)

    # 1. Generate viral script, metadata, and image prompts
    content: ShortContent = _run_with_retry(
        cfg, "llm", generate_short_content, cfg, topic_hint
    )
    logger.info("Generated title=%r (%d prompts)", content.title, len(content.image_prompts))

    # 2. Synthesize narration audio (async edge-tts)
    duration_s: float = _run_with_retry(
        cfg,
        "tts",
        lambda: asyncio.run(synthesize_speech(content.script, audio_path, cfg)),
    )

    # 3. Transcribe audio to word-level ASS subtitles
    _run_with_retry(cfg, "asr", transcribe_to_ass, audio_path, ass_path, cfg)

    # 4. Fetch and validate visual frames from Pollinations.ai
    image_paths: list[Path] = _run_with_retry(
        cfg, "images", fetch_images, content.image_prompts, images_dir, cfg
    )

    # 5. Render final 1080x1920 vertical video with raw FFmpeg
    _run_with_retry(
        cfg,
        "render",
        render_video,
        image_paths,
        audio_path,
        ass_path,
        video_path,
        duration_s,
        cfg,
    )

    # 6. Upload to YouTube headlessly (unless skipped)
    youtube_video_id: str | None = None
    if skip_upload:
        logger.info("Skipping YouTube upload (--skip-upload). Output: %s", video_path)
    else:
        youtube_video_id = _run_with_retry(
            cfg,
            "youtube_upload",
            upload_video,
            video_path,
            content.title,
            content.description,
            content.tags,
            cfg,
        )
        if cfg.cleanup_after_upload:
            cleanup_workspace(run_dir)

    return PipelineResult(
        run_id=run_id,
        content=content,
        video_path=video_path,
        duration_s=duration_s,
        youtube_video_id=youtube_video_id,
    )


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Autonomous headless YouTube Shorts generator and uploader."
    )
    parser.add_argument(
        "--topic",
        type=str,
        default=None,
        help="Optional topic hint to steer the generated script.",
    )
    parser.add_argument(
        "--skip-upload",
        action="store_true",
        help="Render the video locally without uploading to YouTube.",
    )
    parser.add_argument(
        "--log-level",
        type=str,
        default="INFO",
        choices=["DEBUG", "INFO", "WARNING", "ERROR"],
        help="Logging verbosity.",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)
    logging.basicConfig(
        level=getattr(logging, args.log_level),
        format="%(asctime)s | %(levelname)-7s | %(name)s | %(message)s",
    )
    result = run_pipeline(topic_hint=args.topic, skip_upload=args.skip_upload)
    logger.info(
        "Done. run_id=%s duration=%.2fs video=%s youtube_id=%s",
        result.run_id,
        result.duration_s,
        result.video_path,
        result.youtube_video_id,
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
