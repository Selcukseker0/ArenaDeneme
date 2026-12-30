"""Find and neutralise duplicate uploads on a YouTube channel.

A background job that publishes the same video twice is not just a cosmetic
problem: YouTube treats near-identical uploads as reused content and stops
recommending any of them. This tool lists the channel's own uploads, groups
them by *content*, and reports the duplicates.

The title is **not** a reliable identity. Early uploads used a generic title
template ("FUTBOL #1 | 3 Zor Soru!"), so two different episodes carried the
same title while one single episode was published twice under two different
titles. The description is the stable identity instead: its first line is the
pack's call-to-action, which differs for every pack. Copies of one pack share
that line *and* their duration, which is used as a second signal.

By default duplicates are made ``private`` (reversible). Pass ``--delete`` to
remove them permanently.

Requires the ``youtube.force-ssl`` scope. The daily upload workflow only uses
``youtube.upload``, so run this with a token that carries the manage scope::

    python -m shorts_engine.manage_duplicates --token-path shorts_engine/token_uk.json
"""

from __future__ import annotations

import argparse
import json
import logging
import re
from collections import defaultdict
from pathlib import Path
from typing import Any

from shorts_engine.config import load_settings
from shorts_engine.token_utils import (
    describe_token_text,
    parse_token_text,
)
from shorts_engine.token_utils import token_fingerprint as token_fingerprint_of
from shorts_engine.services.youtube_client import (
    MANAGE_SCOPES,
    build_youtube_service,
    delete_video,
    list_own_videos,
    set_video_privacy,
)

logger = logging.getLogger(__name__)


# Trailing hashtag tokens, e.g. " #data #facts #shorts".
_TRAILING_TAGS_RE = re.compile(r"(?:#\s*\w+\s*)+$")
_WHITESPACE_RE = re.compile(r"\s+")
# ISO 8601 duration, e.g. "PT17S" or "PT2M13S".
_DURATION_RE = re.compile(r"^PT(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?$")


def _normalise(text: str) -> str:
    """Fold a string into a comparable key."""
    return _WHITESPACE_RE.sub(" ", (text or "").strip()).lower()


def content_key(video: dict[str, Any]) -> str:
    """Identity of the published video.

    The first line of the description is the pack's call-to-action. Every
    pack has its own, so two uploads of the same pack share it even when the
    title changed in between, while two different episodes never share it.

    Videos without a description fall back to their title.
    """
    snippet = video.get("snippet") or {}
    description = str(snippet.get("description") or "")
    for line in description.splitlines():
        line = line.strip()
        if not line:
            continue
        return "cta:" + _normalise(_TRAILING_TAGS_RE.sub("", line))
    return "title:" + _normalise(str(snippet.get("title") or ""))


def duration_seconds(video: dict[str, Any]) -> float | None:
    """Video length in seconds, when the API reported it."""
    raw = (video.get("contentDetails") or {}).get("duration")
    if not raw:
        return None
    match = _DURATION_RE.match(str(raw))
    if not match:
        return None
    hours, minutes, seconds = (int(part or 0) for part in match.groups())
    return hours * 3600 + minutes * 60 + seconds


def privacy_status(video: dict[str, Any]) -> str:
    """Current visibility of the video."""
    return str((video.get("status") or {}).get("privacyStatus") or "").lower()


def _cluster_by_duration(
    items: list[dict[str, Any]],
    tolerance: float,
) -> list[list[dict[str, Any]]]:
    """Split videos that share a key but differ in length.

    Two uploads of one pack have the same duration. When two *different*
    episodes end up with the same call-to-action, the duration is what tells
    them apart, so they are never merged.
    """
    known = [v for v in items if duration_seconds(v) is not None]
    unknown = [v for v in items if duration_seconds(v) is None]
    if len(known) < 2:
        # Nothing to corroborate with: the key alone decides.
        return [list(items)]

    clusters: list[list[dict[str, Any]]] = []
    for video in sorted(known, key=duration_seconds):
        if clusters and abs(
            (duration_seconds(video) or 0.0) - (duration_seconds(clusters[-1][-1]) or 0.0)
        ) <= tolerance:
            clusters[-1].append(video)
        else:
            clusters.append([video])
    if unknown:
        # A video without a length carries no signal; it joins the first
        # cluster instead of silently disappearing from the report.
        clusters[0].extend(unknown)
    return clusters


def group_by_content(
    videos: list[dict[str, Any]],
    duration_tolerance: float = 2.0,
) -> dict[str, list[dict[str, Any]]]:
    """Group videos that are the same upload.

    The description's first line is the identity; the duration corroborates
    it. Titles are only used for videos that have no description at all.
    """
    buckets: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for video in videos:
        key = content_key(video)
        if key in ("cta:", "title:"):
            continue
        buckets[key].append(video)

    groups: dict[str, list[dict[str, Any]]] = {}
    for key, items in buckets.items():
        clusters = _cluster_by_duration(items, duration_tolerance)
        if len(clusters) > 1:
            logger.warning(
                "Several different videos share the call-to-action %r; they are "
                "kept apart because their durations differ.",
                key,
            )
        for index, cluster in enumerate(clusters):
            if len(cluster) > 1:
                label = key if len(clusters) == 1 else f"{key}#{index + 1}"
                groups[label] = cluster
    return groups


def view_count(video: dict[str, Any]) -> int:
    """Number of views, or 0 when the statistics are missing."""
    raw = video.get("statistics", {}).get("viewCount")
    try:
        return int(raw)
    except (TypeError, ValueError):
        return 0


def choose_survivor(items: list[dict[str, Any]]) -> dict[str, Any]:
    """Pick the copy that must stay public.

    The one with the most views is kept: it already carries the channel's
    engagement and is the strongest candidate for the algorithm. Ties are
    broken by the earliest publish date.
    """
    return min(
        items,
        key=lambda v: (-view_count(v), v.get("snippet", {}).get("publishedAt") or ""),
    )


def choose_group_survivor(items: list[dict[str, Any]]) -> dict[str, Any] | None:
    """Pick the copy to keep, never hiding the only public one.

    A copy that is already private is not a candidate: hiding the public one
    would leave the channel with nothing visible for that episode.
    """
    public = [item for item in items if privacy_status(item) == "public"]
    if not public:
        return None
    return choose_survivor(public)


HISTORY_FILES = (
    Path("shorts_engine/upload_history.json"),
    Path("shorts_engine/chat_upload_history.json"),
    Path("shorts_engine/data_upload_history.json"),
    Path("shorts_engine/canvas_upload_history.json"),
)


def repoint_history(hidden_to_kept: dict[str, str]) -> list[str]:
    """Point history entries at the surviving copy of a hidden video.

    The pipeline's bookkeeping must not reference a video that is no longer
    public, otherwise the channel record and the history disagree.
    """
    updated: list[str] = []
    for path in HISTORY_FILES:
        if not path.is_file():
            continue
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue

        changed = False

        def _rewrite(obj: Any) -> None:
            nonlocal changed
            if isinstance(obj, dict):
                video_id = obj.get("video_id")
                if video_id in hidden_to_kept:
                    obj["video_id"] = hidden_to_kept[video_id]
                    obj["replaced_by"] = hidden_to_kept[video_id]
                    changed = True
                for value in obj.values():
                    _rewrite(value)
            elif isinstance(obj, list):
                for value in obj:
                    _rewrite(value)

        _rewrite(raw)
        if changed:
            path.write_text(json.dumps(raw, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
            updated.append(path.as_posix())
    return updated


def report(groups: dict[str, list[dict[str, Any]]]):
    """Print the duplicate groups and return them."""
    for label, items in groups.items():
        logger.warning("DUPLICATE: %r (%d copies)", label, len(items))
        survivor = choose_group_survivor(items)
        for item in items:
            snippet = item.get("snippet", {})
            status = item.get("status", {})
            mark = "KEEP" if item.get("id") == (survivor or {}).get("id") else "HIDE"
            logger.warning(
                "    [%s] %s  published=%s  privacy=%s  views=%s  length=%ss  %s",
                mark,
                item.get("id"),
                snippet.get("publishedAt"),
                status.get("privacyStatus"),
                view_count(item),
                duration_seconds(item),
                snippet.get("title"),
            )
    return list(groups.items())


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--token-path", type=Path, default=None, help="Override YOUTUBE_TOKEN_PATH.")
    parser.add_argument("--delete", action="store_true", help="Delete duplicates instead of privatising them.")
    parser.add_argument("--dry-run", action="store_true", help="Only report, do not change anything.")
    parser.add_argument(
        "--duration-tolerance",
        type=float,
        default=2.0,
        help=(
            "How many seconds two copies of the same episode may differ in "
            "length before they are treated as different episodes."
        ),
    )
    parser.add_argument(
        "--report",
        type=Path,
        default=Path("shorts_engine/duplicate_report.json"),
        help="Where to write the machine-readable outcome.",
    )
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s | %(levelname)-7s | %(message)s")

    def _write_report(payload: dict[str, Any]) -> None:
        """Persist the outcome so it survives a failed run."""
        try:
            args.report.parent.mkdir(parents=True, exist_ok=True)
            args.report.write_text(
                json.dumps(payload, indent=2, ensure_ascii=False) + "\n",
                encoding="utf-8",
            )
        except OSError as exc:
            logger.warning("Could not write report: %s", exc)

    cfg = load_settings()
    if args.token_path is not None:
        from dataclasses import replace

        cfg = replace(cfg, token_path=args.token_path)

    # Record what the token actually carries. A token that was refreshed with
    # a wider scope still serves a cached access token minted for the old,
    # narrower scope, which shows up as a 403 on the first API call.
    token_path = args.token_path or cfg.token_path
    token_scopes: list[str] = []
    token_error = ""
    token_fingerprint = "-"
    token_shape: dict[str, Any] = {}
    try:
        raw_text = token_path.read_text(encoding="utf-8-sig")
        raw_token = parse_token_text(raw_text)
        token_scopes = list(raw_token.get("scopes") or [])
        token_fingerprint = token_fingerprint_of(raw_token)
    except FileNotFoundError:
        token_error = f"No token file at {token_path}. The channel secret is missing or empty."
    except ValueError:
        try:
            token_shape = describe_token_text(
                token_path.read_text(encoding="utf-8", errors="replace")
            )
        except OSError:
            token_shape = {}
        token_error = (
            f"The token file {token_path} is not valid JSON. The channel secret is "
            "probably empty, truncated or mangled by the shell."
        )
    except OSError as exc:
        token_error = f"The token file {token_path} could not be read: {exc}"

    if token_error:
        logger.error("%s", token_error)
        _write_report(
            {
                "status": "error",
                "stage": "token",
                "error": token_error[:2000],
                "token_scopes": token_scopes,
                "token_fingerprint": token_fingerprint,
                "token_value_shape": token_shape,
                "requested_scopes": list(MANAGE_SCOPES),
                "hint": (
                    "Check that the repository secret for this channel holds a valid "
                    "token JSON."
                ),
            }
        )
        return 1

    try:
        service = build_youtube_service(cfg, scopes=MANAGE_SCOPES)
        videos = list_own_videos(service)
    except Exception as exc:  # noqa: BLE001
        message = str(exc)
        scope_problem = "invalid_scope" in message or "insufficient authentication scopes" in message
        if scope_problem:
            logger.error(
                "The stored token was never granted the youtube.force-ssl scope, "
                "and a refresh token can only be upgraded to scopes the user "
                "already consented to. Re-authorise once with "
                "`python -m shorts_engine.auth_setup` (a browser confirmation is "
                "required) and update the token secret."
            )
        else:
            logger.error(
                "Could not list the channel's videos (%s). This tool needs the "
                "youtube.force-ssl scope; the daily upload token only has youtube.upload.",
                exc,
            )
        _write_report(
            {
                "status": "error",
                "stage": "list",
                "error": message[:2000],
                "token_scopes": token_scopes,
                "token_fingerprint": token_fingerprint,
                "token_value_shape": token_shape,
                "requested_scopes": list(MANAGE_SCOPES),
                "hint": (
                    "Re-authorise with `python -m shorts_engine.auth_setup` to grant "
                    "the youtube.force-ssl scope, then update the token secret."
                    if scope_problem
                    else ""
                ),
            }
        )
        return 1

    groups = group_by_content(videos, duration_tolerance=args.duration_tolerance)
    if not groups:
        logger.info("No duplicate uploads found across %d uploads.", len(videos))
        _write_report(
            {
                "status": "clean",
                "uploads": len(videos),
                "duplicates": [],
                "token_scopes": token_scopes,
                "token_fingerprint": token_fingerprint,
                "token_value_shape": token_shape,
            }
        )
        return 0

    report(groups)

    if args.dry_run:
        logger.info("Dry run: nothing was changed.")
        _write_report(
            {
                "status": "dry-run",
                "uploads": len(videos),
                "token_scopes": token_scopes,
                "token_fingerprint": token_fingerprint,
                "token_value_shape": token_shape,
                "duplicates": {
                    label: [item.get("id") for item in items] for label, items in groups.items()
                },
            }
        )
        return 0

    kept: dict[str, str] = {}
    changed: list[str] = []
    hidden_to_kept: dict[str, str] = {}
    for label, items in groups.items():
        keep = choose_group_survivor(items)
        if keep is None:
            logger.warning("All copies of %r are already private; nothing to do.", label)
            continue
        survivor_id = str(keep.get("id"))
        kept[label] = survivor_id
        for item in items:
            if item.get("id") == keep.get("id"):
                continue
            video_id = str(item.get("id"))
            hidden_to_kept[video_id] = survivor_id
            if privacy_status(item) != "public":
                logger.info("%s is already %s; leaving it alone.", video_id, privacy_status(item))
                continue
            try:
                if args.delete:
                    delete_video(video_id, service)
                else:
                    set_video_privacy(video_id, "private", service)
                changed.append(video_id)
            except Exception as exc:  # noqa: BLE001
                logger.warning("Could not neutralise %s: %s", video_id, exc)
                hidden_to_kept.pop(video_id, None)

    touched = repoint_history(hidden_to_kept)
    if touched:
        logger.info("History files updated: %s", ", ".join(touched))

    logger.info("Done. %d duplicate copies were neutralised.", len(changed))
    _write_report(
        {
            "status": "ok",
            "uploads": len(videos),
            "token_scopes": token_scopes,
                "token_fingerprint": token_fingerprint,
                "token_value_shape": token_shape,
            "action": "delete" if args.delete else "private",
            "kept": kept,
            "changed": changed,
            "history_updated": touched,
        }
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
