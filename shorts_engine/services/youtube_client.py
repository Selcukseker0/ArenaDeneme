"""Headless YouTube Data API v3 uploader using stored OAuth2 refresh tokens."""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any, Sequence

from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build
from googleapiclient.http import MediaFileUpload

from shorts_engine.config import Settings

logger = logging.getLogger(__name__)

YOUTUBE_UPLOAD_SCOPE = "https://www.googleapis.com/auth/youtube.upload"
SCOPES: tuple[str, ...] = (YOUTUBE_UPLOAD_SCOPE,)


def load_credentials(token_path: Path) -> Credentials:
    """Load OAuth2 credentials from ``token.json`` and refresh headlessly."""
    if not token_path.is_file():
        raise FileNotFoundError(
            f"YouTube token file not found at {token_path}. "
            "Run `python -m shorts_engine.auth_setup` once to generate it."
        )

    raw = json.loads(token_path.read_text(encoding="utf-8"))
    creds = Credentials(
        token=raw.get("token"),
        refresh_token=raw["refresh_token"],
        token_uri=raw.get("token_uri", "https://oauth2.googleapis.com/token"),
        client_id=raw["client_id"],
        client_secret=raw["client_secret"],
        scopes=raw.get("scopes", list(SCOPES)),
    )

    if not creds.valid:
        logger.info("Refreshing YouTube OAuth2 access token headlessly...")
        creds.refresh(Request())
        # Persist the refreshed access token back without losing refresh_token.
        raw["token"] = creds.token
        token_path.write_text(json.dumps(raw, indent=2), encoding="utf-8")

    return creds


def build_video_body(
    title: str,
    description: str,
    tags: Sequence[str],
    settings: Settings,
) -> dict[str, Any]:
    """Build the YouTube ``videos.insert`` request body."""
    clean_title = title.replace("<", "").replace(">", "").strip()[:100]
    clean_desc = description.replace("<", "").replace(">", "").strip()
    return {
        "snippet": {
            "title": clean_title,
            "description": clean_desc,
            "tags": list(tags),
            "categoryId": settings.youtube_category_id,
            "defaultLanguage": settings.youtube_default_language,
        },
        "status": {
            "privacyStatus": settings.youtube_privacy_status,
            "selfDeclaredMadeForKids": settings.youtube_made_for_kids,
            "containsSyntheticMedia": settings.youtube_contains_synthetic_media,
        },
        "paidProductPlacementDetails": {
            "hasPaidProductPlacement": False,
        },
    }


def upload_video(
    video_path: Path,
    title: str,
    description: str,
    tags: Sequence[str],
    settings: Settings,
    youtube_service: Any | None = None,
) -> str:
    """Upload a video to YouTube headlessly using a resumable upload.

    Returns:
        The uploaded YouTube video ID.
    """
    if not video_path.is_file():
        raise FileNotFoundError(f"Video file not found: {video_path}")

    if youtube_service is None:
        creds = load_credentials(settings.token_path)
        youtube_service = build("youtube", "v3", credentials=creds, cache_discovery=False)

    body = build_video_body(title, description, tags, settings)
    media = MediaFileUpload(
        str(video_path),
        mimetype="video/mp4",
        resumable=True,
        chunksize=5 * 1024 * 1024,
    )

    logger.info(
        "Uploading %s to YouTube (privacyStatus=%s)...",
        video_path.name,
        settings.youtube_privacy_status,
    )
    request = youtube_service.videos().insert(
        part="snippet,status,paidProductPlacementDetails",
        body=body,
        media_body=media,
    )

    response: dict[str, Any] | None = None
    while response is None:
        status, response = request.next_chunk()
        if status is not None:
            logger.info("Upload progress: %d%%", int(status.progress() * 100))

    video_id = str(response["id"])
    logger.info("Upload complete: https://www.youtube.com/shorts/%s", video_id)
    return video_id
