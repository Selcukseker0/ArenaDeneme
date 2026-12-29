"""Find and neutralise duplicate uploads on a YouTube channel.

A background job that publishes the same video twice is not just a cosmetic
problem: YouTube treats near-identical uploads as reused content and stops
recommending any of them. This tool lists the channel's own uploads, groups
them by title, and reports the duplicates.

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
from collections import defaultdict
from pathlib import Path
from typing import Any

from shorts_engine.config import load_settings
from shorts_engine.services.youtube_client import (
    MANAGE_SCOPES,
    build_youtube_service,
    delete_video,
    list_own_videos,
    set_video_privacy,
)

logger = logging.getLogger(__name__)


def group_by_title(videos: list[dict[str, Any]]) -> dict[str, list[dict[str, Any]]]:
    """Group videos by their (normalised) title."""
    groups: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for video in videos:
        title = (video.get("snippet", {}).get("title") or "").strip().lower()
        if not title:
            continue
        groups[title].append(video)
    return {title: items for title, items in groups.items() if len(items) > 1}


def report(groups: dict[str, list[dict[str, Any]]]) -> list[tuple[str, list[dict[str, Any]]]]:
    """Print the duplicate groups and return them."""
    for title, items in groups.items():
        logger.warning("DUPLICATE: %r (%d copies)", title, len(items))
        for item in items:
            snippet = item.get("snippet", {})
            status = item.get("status", {})
            stats = item.get("statistics", {})
            logger.warning(
                "    %s  published=%s  privacy=%s  views=%s",
                item.get("id"),
                snippet.get("publishedAt"),
                status.get("privacyStatus"),
                stats.get("viewCount"),
            )
    return list(groups.items())


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--token-path", type=Path, default=None, help="Override YOUTUBE_TOKEN_PATH.")
    parser.add_argument("--delete", action="store_true", help="Delete duplicates instead of privatising them.")
    parser.add_argument("--dry-run", action="store_true", help="Only report, do not change anything.")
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
    token_scopes: list[str] = []
    try:
        raw_token = json.loads(args.token_path.read_text(encoding="utf-8")) if args.token_path else json.loads(cfg.token_path.read_text(encoding="utf-8"))
        token_scopes = list(raw_token.get("scopes") or [])
    except (OSError, ValueError):
        token_scopes = []

    try:
        service = build_youtube_service(cfg, scopes=MANAGE_SCOPES)
        videos = list_own_videos(service)
    except Exception as exc:  # noqa: BLE001
        message = str(exc)
        if "invalid_scope" in message:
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
                "requested_scopes": list(MANAGE_SCOPES),
                "hint": (
                    "Re-authorise with `python -m shorts_engine.auth_setup` to grant "
                    "the youtube.force-ssl scope, then update the token secret."
                    if "invalid_scope" in message
                    else ""
                ),
            }
        )
        return 1

    groups = group_by_title(videos)
    if not groups:
        logger.info("No duplicate titles found across %d uploads.", len(videos))
        _write_report(
            {
                "status": "clean",
                "uploads": len(videos),
                "duplicates": [],
                "token_scopes": token_scopes,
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
                "duplicates": {
                    title: [item.get("id") for item in items] for title, items in groups.items()
                },
            }
        )
        return 0

    kept: dict[str, str] = {}
    changed: list[str] = []
    for title, items in groups.items():
        # Keep the oldest copy: it has the most accumulated views and the
        # earliest publish date, so it is the strongest candidate for the
        # algorithm.
        keep = min(items, key=lambda v: v.get("snippet", {}).get("publishedAt") or "")
        kept[title] = str(keep.get("id"))
        for item in items:
            if item.get("id") == keep.get("id"):
                continue
            video_id = str(item.get("id"))
            try:
                if args.delete:
                    delete_video(video_id, service)
                else:
                    set_video_privacy(video_id, "private", service)
                changed.append(video_id)
            except Exception as exc:  # noqa: BLE001
                logger.warning("Could not neutralise %s: %s", video_id, exc)

    logger.info("Done. %d duplicate copies were neutralised.", len(changed))
    _write_report(
        {
            "status": "ok",
            "uploads": len(videos),
            "token_scopes": token_scopes,
            "action": "delete" if args.delete else "private",
            "kept": kept,
            "changed": changed,
        }
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
