"""Headless YouTube Data API v3 uploader using stored OAuth2 refresh tokens."""

from __future__ import annotations

import json
import logging
import time
from pathlib import Path
from typing import Any, Sequence

from google.auth.exceptions import RefreshError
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


class TokenRevokedError(RuntimeError):
    """The stored refresh token no longer works.

    Google expires a refresh token after a while, and re-authorising one
    channel can revoke the tokens of the other channels that share the same
    account. The failure surfaces as ``invalid_grant``, which is easy to
    mistake for a network problem, so it gets its own error type and an
    instruction that says what to do about it.
    """


class TokenScopeError(RuntimeError):
    """The token works, but it was never granted the requested scopes.

    A refresh token can only be upgraded to scopes the user consented to.
    Asking for ``youtube.force-ssl`` on a token that was created without it
    fails with ``invalid_scope`` at the token endpoint.
    """


def load_credentials(
    token_path: Path,
    scopes: Sequence[str] | None = None,
    force_refresh: bool = False,
) -> Credentials:
    """Load OAuth2 credentials from ``token.json`` and refresh headlessly.

    ``scopes`` lets a caller request a wider authorisation than the token
    file was created with. A refresh token can only ever be *upgraded* to
    scopes the user already consented to, so requesting extra scopes that
    were never granted fails at refresh time.

    ``force_refresh`` performs a refresh even when the cached access token
    is still within its lifetime. A health check needs that: a cached
    token proves nothing about the refresh token behind it.
    """
    if not token_path.is_file():
        raise FileNotFoundError(
            f"YouTube token file not found at {token_path}. "
            "Run `python -m shorts_engine.auth_setup` once to generate it."
        )

    raw = json.loads(token_path.read_text(encoding="utf-8"))
    token_scopes = list(raw.get("scopes") or SCOPES)
    requested = list(scopes) if scopes else token_scopes
    creds = Credentials(
        token=raw.get("token"),
        refresh_token=raw["refresh_token"],
        token_uri=raw.get("token_uri", "https://oauth2.googleapis.com/token"),
        client_id=raw["client_id"],
        client_secret=raw["client_secret"],
        scopes=requested,
    )

    # A cached access token was minted for the scopes the token had *when it
    # was saved*. If wider scopes are requested now, that cached token is not
    # enough: the API answers with "insufficient authentication scopes" even
    # though the refresh token carries the wider grant. Force a refresh in
    # that case so the new access token actually has the requested scopes.
    missing = [scope for scope in requested if scope not in token_scopes]
    needs_refresh = force_refresh or not creds.valid or bool(missing)

    if needs_refresh:
        logger.info(
            "Refreshing YouTube OAuth2 access token headlessly (requested scopes: %s)...",
            ", ".join(requested),
        )
        try:
            creds.refresh(Request())
        except RefreshError as exc:
            if "invalid_scope" in str(exc):
                raise TokenScopeError(
                    "The token was never granted the scopes that were requested "
                    f"({exc}). Re-authorise the channel and approve the wider "
                    "scopes, then publish the new token:\n"
                    "  python -m shorts_engine.auth_setup --channel <channel>\n"
                    "  python -m shorts_engine.auth_setup --publish --channel <channel>"
                ) from exc
            raise TokenRevokedError(
                "The refresh token for this channel has expired or been revoked "
                f"({exc}). Re-authorise the channel and publish the new token:\n"
                "  python -m shorts_engine.auth_setup --channel <channel>\n"
                "  python -m shorts_engine.auth_setup --publish --channel <channel>"
            ) from exc
        # Persist the refreshed access token back without losing refresh_token.
        raw["token"] = creds.token
        # Only widen the stored scope list when the refresh actually succeeded
        # with those scopes; a token that cannot be upgraded keeps its old list.
        raw["scopes"] = requested
        token_path.write_text(json.dumps(raw, indent=2), encoding="utf-8")

    return creds


def build_youtube_service(settings: Settings, scopes: Sequence[str] | None = None) -> Any:
    """Create an authenticated YouTube Data API v3 client.

    ``scopes`` defaults to whatever the token file was created with. Pass
    ``MANAGE_SCOPES`` for operations that need to read or change existing
    videos (listing duplicates, changing visibility).
    """
    creds = load_credentials(settings.token_path, scopes=scopes)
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
    attempts: int = 6,
    retry_s: int = 25,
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

    for attempt in range(1, max(1, attempts) + 1):
        try:
            # A fresh upload object per attempt: the previous one may already
            # be in a consumed state after a failed request.
            media = MediaFileUpload(str(thumbnail_path), mimetype="image/jpeg", resumable=False)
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
    fallback_wait_s: int = 45,
) -> None:
    """Block until YouTube finished processing a freshly uploaded video.

    ``thumbnails.set`` fails with ``videoNotFound``/``invalidThumbnail`` while
    the asset is still being transcoded, so we poll first.

    The poll needs read access (``videos.list``). Tokens that only carry the
    ``youtube.upload`` scope cannot list videos, so the first failure falls
    back to a fixed wait (``fallback_wait_s``) instead of burning the whole
    timeout. The fixed wait matters: without it the thumbnail is attached
    while YouTube is still transcoding and the request is rejected.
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
                # The upload-only token cannot list videos, so the processing
                # state is unknown. Give YouTube a moment to transcode before
                # the caller attaches a thumbnail: ``thumbnails.set`` is
                # rejected while the asset is still being processed.
                logger.warning(
                    "Cannot poll processing status for %s (%s); waiting %ds before "
                    "attaching the thumbnail.",
                    video_id,
                    exc,
                    fallback_wait_s,
                )
                time.sleep(fallback_wait_s)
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


def channel_identity(youtube_service: Any) -> dict[str, str]:
    """Which channel the authenticated token actually belongs to.

    The consent screen lets the account pick a channel and the token is
    bound to that pick. Two of the channels carry the same display name,
    so only the handle tells them apart -- and a token bound to the wrong
    channel publishes to the wrong channel, silently.
    """
    response = (
        youtube_service.channels().list(part="snippet", mine=True).execute()
    )
    items = response.get("items") or []
    if not items:
        return {}
    snippet = items[0].get("snippet") or {}
    return {
        "id": str(items[0].get("id") or ""),
        "title": str(snippet.get("title") or ""),
        "handle": str(snippet.get("customUrl") or "").lstrip("@"),
    }


def list_own_videos(
    youtube_service: Any,
    max_results: int = 200,
) -> list[dict[str, Any]]:
    """List the authenticated channel's own uploads.

    ``videos.list`` has no "my videos" filter, so the channel's uploads
    playlist is resolved first and the video ids are then fetched in batches.

    Requires the ``youtube.force-ssl`` scope; the upload-only token used by
    the daily workflow cannot call this method.
    """
    channels = youtube_service.channels().list(part="contentDetails", mine=True).execute()
    items = channels.get("items") or []
    if not items:
        return []
    uploads_playlist = items[0]["contentDetails"]["relatedPlaylists"]["uploads"]

    video_ids: list[str] = []
    page_token: str | None = None
    while len(video_ids) < max_results:
        response = (
            youtube_service.playlistItems()
            .list(
                playlistId=uploads_playlist,
                part="contentDetails",
                maxResults=min(50, max_results - len(video_ids)),
                pageToken=page_token,
            )
            .execute()
        )
        for entry in response.get("items") or []:
            video_id = entry.get("contentDetails", {}).get("videoId")
            if video_id:
                video_ids.append(video_id)
        page_token = response.get("nextPageToken")
        if not page_token:
            break

    videos: list[dict[str, Any]] = []
    for start in range(0, len(video_ids), 50):
        chunk = video_ids[start : start + 50]
        response = (
            youtube_service.videos()
            .list(part="snippet,status,statistics,contentDetails", id=",".join(chunk))
            .execute()
        )
        videos.extend(response.get("items") or [])
    return videos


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
