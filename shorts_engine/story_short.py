"""Standalone 2D Cartoon Story Shorts generator.

Completely isolated from `orbit_quiz.py` and `auto_upload.py` so the live
daily Orbit Quiz automation is never affected.

Usage:
    python -m shorts_engine.story_short --topic "Bizi karda sokağa attı, 18 yıl sonra kapısını çaldım" --skip-upload
"""
from __future__ import annotations

import argparse
import asyncio
import json
import logging
from pathlib import Path

from google import genai
from google.genai import types
from pydantic import BaseModel, Field

from shorts_engine.config import load_settings
from shorts_engine.services.image_service import download_single_image
from shorts_engine.services.transcriber import transcribe_to_ass
from shorts_engine.services.tts_service import probe_audio_duration, synthesize_speech
from shorts_engine.services.video_engine import render_video

logger = logging.getLogger(__name__)

STYLE_LOCK = (
    "2D flat vector cartoon illustration, clean bold dark outlines, "
    "expressive simple faces, warm cinematic lighting, vertical 9:16 composition, "
    "no text, no watermark, no speech bubbles"
)


class StoryScene(BaseModel):
    narration: str = Field(..., description="Short dramatic sentence in the target language.")
    action: str = Field(..., description="English visual action & setting for this scene.")


class StoryScript(BaseModel):
    title: str
    character_sheet: str = Field(..., description="Consistent English visual description of main characters.")
    scenes: list[StoryScene] = Field(..., min_length=4, max_length=6)


def generate_story_script(api_key: str, model: str, topic: str, language: str = "tr") -> StoryScript:
    client = genai.Client(api_key=api_key)
    lang_name = "Turkish" if language == "tr" else "English"
    prompt = (
        f"Write a short emotional/plot-twist story for a YouTube Short in {lang_name}.\n"
        f"Topic: {topic}\n"
        "Return JSON with:\n"
        "- title: catchy Short title (max 70 chars)\n"
        "- character_sheet: concise English description of the 2-3 main characters (age, clothes, hair, colors)\n"
        "- scenes: 5 scenes, each with 'narration' (1-2 punchy sentences) and 'action' (English visual scene description)."
    )
    resp = client.models.generate_content(
        model=model,
        contents=prompt,
        config=types.GenerateContentConfig(
            response_mime_type="application/json",
            response_schema=StoryScript,
            temperature=0.8,
        ),
    )
    return StoryScript.model_validate(json.loads(resp.text))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Generate a standalone 2D Cartoon Story Short.")
    parser.add_argument("--topic", required=True, help="Story hook or premise.")
    parser.add_argument("--language", choices=["tr", "en"], default="tr")
    parser.add_argument("-o", "--output", type=Path, default=Path("shorts_engine/output/story_demo.mp4"))
    parser.add_argument("--skip-upload", action="store_true", help="Do not upload to YouTube (default behavior).")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s | %(levelname)-7s | %(message)s")

    cfg = load_settings()
    if not cfg.gemini_api_key:
        raise RuntimeError("Missing GEMINI_API_KEY in shorts_engine/.env")

    story = generate_story_script(cfg.gemini_api_key, cfg.gemini_model, args.topic, args.language)
    logger.info("Story title: %s (%d scenes)", story.title, len(story.scenes))

    work_dir = Path("shorts_engine/output/_story_work")
    work_dir.mkdir(parents=True, exist_ok=True)
    from dataclasses import replace

    full_text = " ".join(s.narration.strip() for s in story.scenes)
    audio_path = work_dir / "narration.mp3"
    voice = "tr-TR-AhmetNeural" if args.language == "tr" else "en-US-ChristopherNeural"
    run_cfg = replace(cfg, tts_voice=voice, whisper_language=args.language)
    duration_s = asyncio.run(synthesize_speech(full_text, audio_path, settings=run_cfg))

    image_paths: list[Path] = []
    for idx, scene in enumerate(story.scenes):
        prompt = f"{STYLE_LOCK}. Characters: {story.character_sheet}. Scene: {scene.action}"
        img_path = work_dir / f"scene_{idx:02d}.png"
        download_single_image(prompt, img_path, settings=run_cfg)
        image_paths.append(img_path)

    ass_path = work_dir / "captions.ass"
    transcribe_to_ass(audio_path, ass_path, settings=run_cfg)

    render_video(
        images=image_paths,
        audio_path=audio_path,
        subtitle_path=ass_path,
        output_path=args.output,
        audio_duration=duration_s,
        settings=run_cfg,
    )
    logger.info("Story Short rendered successfully: %s", args.output)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
