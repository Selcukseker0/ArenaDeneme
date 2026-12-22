"""Structured viral Shorts content generation using the Google GenAI SDK.

Uses `response_mime_type="application/json"` together with a strict Pydantic
schema (`response_json_schema`) and avoids deprecated sampling parameters.
"""

from __future__ import annotations

import logging
from typing import Any

from google import genai
from google.genai import types
from pydantic import BaseModel, Field, field_validator

from shorts_engine.config import Settings

logger = logging.getLogger(__name__)


class ShortContent(BaseModel):
    """Strictly typed JSON payload returned by Gemini."""

    title: str = Field(
        ...,
        max_length=60,
        description="SEO-optimized YouTube Shorts title strictly under 60 characters.",
    )
    description: str = Field(
        ...,
        description="Shorts description including relevant #hashtags.",
    )
    tags: list[str] = Field(
        ...,
        min_length=3,
        max_length=15,
        description="List of SEO keyword tags without leading '#'.",
    )
    script: str = Field(
        ...,
        min_length=80,
        description="Complete voiceover narration script (~25-35 seconds of speech).",
    )
    image_prompts: list[str] = Field(
        ...,
        min_length=1,
        max_length=10,
        description="Cinematic vertical (9:16) image generation prompts in English.",
    )

    @field_validator("title")
    @classmethod
    def _clean_title(cls, value: str) -> str:
        cleaned = value.replace("<", "").replace(">", "").strip()
        if not cleaned:
            raise ValueError("title must not be empty")
        if len(cleaned) > 60:
            cleaned = cleaned[:57].rstrip() + "..."
        return cleaned

    @field_validator("tags")
    @classmethod
    def _clean_tags(cls, values: list[str]) -> list[str]:
        result: list[str] = []
        seen: set[str] = set()
        for raw in values:
            tag = raw.strip().lstrip("#")
            if tag and tag.lower() not in seen:
                seen.add(tag.lower())
                result.append(tag)
        return result


def build_prompt(settings: Settings, topic_hint: str | None = None) -> str:
    """Create the content-generation prompt for Gemini."""
    hint_line = (
        f"Focus specifically on this topic hint: {topic_hint}\n" if topic_hint else ""
    )
    return (
        "You are a viral YouTube Shorts scriptwriter and creative director.\n"
        f"Language for title, description, tags, and script: {settings.content_language}\n"
        f"Niche: {settings.content_niche}\n"
        f"{hint_line}"
        "Requirements:\n"
        "1. Pick ONE high-retention, curiosity-provoking true fact, paradox, or dark history mystery.\n"
        "2. Open the script with a strong 2-second hook. Total script length: ~65 to 95 words "
        "(about 25-35 seconds of natural spoken narration).\n"
        "3. Do NOT include stage directions, emojis, brackets, or speaker labels in `script`—only "
        "clean text meant to be read aloud by TTS.\n"
        "4. `title` MUST be under 60 characters and contain no '<' or '>' characters.\n"
        "5. `description` should be concise and include 3-5 relevant #hashtags including #shorts.\n"
        f"6. `image_prompts` MUST contain exactly {settings.image_count} detailed, cinematic, "
        "photorealistic English prompts composed for a vertical 9:16 frame with dramatic lighting "
        "and NO text overlays or watermarks.\n"
        "Return ONLY valid JSON matching the requested schema."
    )


def _resolve_thinking_config(thinking_level: str) -> types.ThinkingConfig | None:
    level = thinking_level.strip().upper()
    if not level or level == "NONE":
        return None
    try:
        enum_value = types.ThinkingLevel(level)
    except ValueError:
        logger.warning("Unknown GEMINI_THINKING_LEVEL=%r; skipping thinking_config.", level)
        return None
    return types.ThinkingConfig(thinking_level=enum_value)


def generate_short_content(
    settings: Settings,
    topic_hint: str | None = None,
    client: Any | None = None,
) -> ShortContent:
    """Generate and validate a complete Shorts content bundle using Gemini.

    Args:
        settings: Pipeline configuration.
        topic_hint: Optional topic steer for the script.
        client: Optional pre-built ``google.genai.Client`` (useful for testing).

    Returns:
        Validated ``ShortContent`` instance.
    """
    if client is None:
        if not settings.gemini_api_key:
            raise ValueError(
                "GEMINI_API_KEY is missing. Set it in your environment or .env file."
            )
        client = genai.Client(api_key=settings.gemini_api_key)

    config_kwargs: dict[str, Any] = {
        "response_mime_type": "application/json",
        "response_json_schema": ShortContent.model_json_schema(),
        "system_instruction": (
            "You produce strictly valid JSON for autonomous vertical short-form videos."
        ),
    }
    thinking_cfg = _resolve_thinking_config(settings.gemini_thinking_level)
    if thinking_cfg is not None:
        config_kwargs["thinking_config"] = thinking_cfg

    config = types.GenerateContentConfig(**config_kwargs)
    prompt = build_prompt(settings, topic_hint=topic_hint)

    logger.info("Requesting script from Gemini model=%s", settings.gemini_model)
    response = client.models.generate_content(
        model=settings.gemini_model,
        contents=prompt,
        config=config,
    )

    raw_text = getattr(response, "text", None)
    if not raw_text:
        raise RuntimeError("Gemini returned an empty response body.")

    content = ShortContent.model_validate_json(raw_text)
    if len(content.image_prompts) != settings.image_count:
        logger.warning(
            "Expected %d image prompts, got %d; proceeding with returned list.",
            settings.image_count,
            len(content.image_prompts),
        )
    return content
