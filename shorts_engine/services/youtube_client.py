"""Headless YouTube Data API v3 uploader using stored OAuth2 refresh tokens."""

from __future__ import annotations

import json
import logging
import time
from pathlib import Path
from typing import Any, Sequence

from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build
from googleapiclient.http import MediaFileUpload

from shorts_engine.config import Settings

logger = logging.getLogger(__name__)

YOUTUBE_UPLOAD_SCOPE = "https://www.googleapis.com/auth/youtube.upload"
# Needed for videos.list / videos.update / videos.delete (visibility changes
# and removing duplicate uploads). Not required for the daily upload flow.
YOUTUBE_MANAGE_SCOPE = "https://www.googleapis.com/auth/youtube.force-ssl"

SCOPES: tuple[str, ...] = (YOUTUBE_UPLOAD_SCOPE,)
MANAGE_SCOPES: tuple[str, ...] = (YOUTUBE_UPLOAD_SCOPE, YOUTUBE_MANAGE_SCOPE)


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


def build_youtube_service(settings: Settings) -> Any:
    """Create an authenticated YouTube Data API v3 client."""
    creds = load_credentials(settings.token_path)
    return build("youtube", "v3", credentials=creds, cache_discovery=False)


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
        youtube_service = build_youtube_service(settings)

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


def upload_thumbnail(
    video_id: str,
    thumbnail_path: Path,
    youtube_service: Any | None = None,
    settings: Settings | None = None,
    attempts: int = 3,
    retry_s: int = 20,
) -> bool:
    """Attach a custom thumbnail to an uploaded video.

    YouTube picks an auto-generated frame by default, which for the Quiz and
    Chat Story formats is a near-empty or mid-transition frame. A custom
    thumbnail is a direct click-through lever.

    ``thumbnails.set`` is rejected while the asset is still being transcoded
    (``videoNotFound`` / ``invalidThumbnail``), so the call is retried a few
    times before giving up.

    Returns ``True`` when the thumbnail was accepted. Failures are logged and
    swallowed: an unverified channel (YouTube requires channel phone
    verification before custom thumbnails are allowed) must never break the
    video upload itself.
    """
    if not thumbnail_path.is_file():
        logger.warning("Thumbnail not found, skipping: %s", thumbnail_path)
        return False

    try:
        if youtube_service is None:
            if settings is None:
                raise ValueError("Either youtube_service or settings must be provided.")
            youtube_service = build_youtube_service(settings)
    except Exception as exc:  # noqa: BLE001 - never fail the upload over a thumbnail
        logger.warning("Could not build YouTube service for thumbnail: %s", exc)
        return False

    media = MediaFileUpload(str(thumbnail_path), mimetype="image/jpeg", resumable=False)

    for attempt in range(1, max(1, attempts) + 1):
        try:
            request = youtube_service.thumbnails().set(videoId=video_id, media_body=media)
            response = request.execute()
            logger.info(
                "Custom thumbnail set for %s: %s",
                video_id,
                (response or {}).get("url", "<unknown>"),
            )
            return True
        except Exception as exc:  # noqa: BLE001 - never fail the upload over a thumbnail
            logger.warning(
                "Could not set custom thumbnail for %s (attempt %d/%d): %s",
                video_id,
                attempt,
                attempts,
                exc,
            )
            if attempt < attempts:
                time.sleep(retry_s)

    return False


def wait_until_processed(
    video_id: str,
    settings: Settings,
    youtube_service: Any | None = None,
    timeout_s: int = 180,
    poll_s: int = 10,
) -> None:
    """Block until YouTube finished processing a freshly uploaded video.

    ``thumbnails.set`` fails with ``videoNotFound``/``invalidThumbnail`` while
    the asset is still being transcoded, so we poll first.

    The poll needs read access (``videos.list``). Tokens that only carry the
    ``youtube.upload`` scope cannot list videos, so the first failure aborts
    the wait instead of burning the whole timeout.
    """
    service = youtube_service or build_youtube_service(settings)
    deadline = time.time() + timeout_s
    first = True
    while time.time() < deadline:
        try:
            response = (
                service.videos()
                .list(part="processingDetails,status", id=video_id)
                .execute()
            )
        except Exception as exc:  # noqa: BLE001
            if first:
                logger.warning(
                    "Cannot poll processing status for %s (%s); attaching thumbnail anyway.",
                    video_id,
                    exc,
                )
                return
            logger.warning("Processing poll failed for %s: %s", video_id, exc)
            time.sleep(poll_s)
            continue

        first = False
        items = response.get("items") or []
        if items:
            status = items[0].get("status", {})
            processing = items[0].get("processingDetails", {})
            if status.get("uploadStatus") == "processed" and not processing.get("processing"):
                logger.info("Video %s is processed; ready for thumbnail.", video_id)
                return
        time.sleep(poll_s)
    logger.warning("Timed out waiting for %s to process; attaching thumbnail anyway.", video_id)


def list_own_videos(
    youtube_service: Any,
    max_results: int = 50,
) -> list[dict[str, Any]]:
    """List the authenticated channel's uploads.

    Requires the ``youtube.force-ssl`` scope; the upload-only token used by
    the daily workflow cannot call this method.
    """
    response = (
        youtube_service.videos()
        .list(part="snippet,status,statistics", forMine=True, maxResults=max_results)
        .execute()
    )
    return list(response.get("items") or [])


def set_video_privacy(
    video_id: str,
    privacy_status: str,
    youtube_service: Any,
) -> bool:
    """Change a video's visibility (``private`` / ``unlisted`` / ``public``)."""
    youtube_service.videos().update(
        part="status",
        body={"id": video_id, "status": {"privacyStatus": privacy_status}},
    ).execute()
    logger.info("Video %s is now %s.", video_id, privacy_status)
    return True


def delete_video(video_id: str, youtube_service: Any) -> bool:
    """Permanently delete a video from the authenticated channel."""
    youtube_service.videos().delete(id=video_id).execute()
    logger.info("Video %s deleted.", video_id)
    return True
