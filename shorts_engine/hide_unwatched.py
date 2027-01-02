"""Hide the videos nobody watched.

A channel keeps a video that nobody opened: the drawing was broken,
the video was the same as the one before it, or the title promised
something the video did not show. Such a video takes up a place on the
channel and tells a viewer that the channel is not worth watching.

A video is hidden, not deleted. `private` can be undone, and the
video keeps its place in the channel's history.

What counts as "nobody watched" is decided by two numbers: how many
views a video has, and how old it is. A video that was published an
hour ago has not been given a chance yet, so it is left alone. A video
that is three days old and has four views was seen by nobody.

Usage::

    python -m shorts_engine.hide_unwatched --token-path shorts_engine/token_canvas.json
    python -m shorts_engine.hide_unwatched --channel canvas --apply --max-views 5
"""

from __future__ import annotations

import argparse
import json
import logging
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from shorts_engine.config import load_settings
from shorts_engine.services.youtube_client import (
    MANAGE_SCOPES,
    build_youtube_service,
    list_own_videos,
)
from shorts_engine.set_visibility import change_visibility

logger = logging.getLogger(__name__)

# A video that nobody watched. Four views in three days is not a
# slow start; it is a video the channel should not keep in public.
DEFAULT_MAX_VIEWS = 5

# A video is given this many days to be found. Before that it is left
# alone: YouTube itself needs a moment to offer a new video.
DEFAULT_MIN_AGE_DAYS = 2.0


def view_count(video: dict[str, Any]) -> int:
    raw = (video.get("statistics") or {}).get("viewCount")
    try:
        return int(raw)
    except (TypeError, ValueError):
        return 0


def age_days(video: dict[str, Any], now: datetime) -> float | None:
    published = str((video.get("snippet") or {}).get("publishedAt") or "")
    if not published:
        return None
    try:
        when = datetime.fromisoformat(published.replace("Z", "+00:00"))
    except ValueError:
        return None
    return (now - when).total_seconds() / 86400.0


def unwatched(
    videos: list[dict[str, Any]],
    max_views: int = DEFAULT_MAX_VIEWS,
    min_age_days: float = DEFAULT_MIN_AGE_DAYS,
    now: datetime | None = None,
) -> list[dict[str, Any]]:
    """The public videos that nobody watched.

    A video that is already private is left alone: it is hidden
    already. A video that has no publication date is left alone too,
    because there is no telling how old it is.
    """
    moment = now or datetime.now(timezone.utc)
    result: list[dict[str, Any]] = []
    for video in videos:
        status = (video.get("status") or {}).get("privacyStatus")
        if status != "public":
            continue
        views = view_count(video)
        if views > max_views:
            continue
        age = age_days(video, moment)
        if age is None or age < min_age_days:
            continue
        result.append(
            {
                "id": video.get("id", ""),
                "title": str((video.get("snippet") or {}).get("title") or ""),
                "views": views,
                "age_days": round(age, 1),
            }
        )
    return result


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--token-path", type=Path, default=None)
    parser.add_argument("--channel", default="", help="The channel the report belongs to.")
    parser.add_argument(
        "--max-views",
        type=int,
        default=DEFAULT_MAX_VIEWS,
        help="Videos with this many views or fewer count as unwatched.",
    )
    parser.add_argument(
        "--min-age-days",
        type=float,
        default=DEFAULT_MIN_AGE_DAYS,
        help="Videos younger than this are left alone.",
    )
    parser.add_argument(
        "--apply",
        action="store_true",
        help="Actually hide the videos. Without it, nothing is changed.",
    )
    parser.add_argument(
        "--report",
        type=Path,
        default=Path("shorts_engine/unwatched_report.json"),
        help="Where the outcome is written.",
    )
    args = parser.parse_args(argv)

    cfg = load_settings()
    if args.token_path is not None:
        from dataclasses import replace

        cfg = replace(cfg, token_path=args.token_path)

    # The videos have to be listed and their visibility has to be
    # changed, so the token has to carry the managing right and not
    # only the uploading one.
    service = build_youtube_service(cfg, scopes=MANAGE_SCOPES)
    videos = list_own_videos(service)
    found = unwatched(
        videos,
        max_views=args.max_views,
        min_age_days=args.min_age_days,
    )

    hidden: list[str] = []
    for video in found:
        if not args.apply:
            logger.info(
                "Would hide %s (%d views, %.1f days old): %s",
                video["id"],
                video["views"],
                video["age_days"],
                video["title"],
            )
            continue
        try:
            change_visibility(service, video["id"], "private")
        except Exception as exc:  # noqa: BLE001 - one failure must not stop the rest
            logger.error("The video %s could not be hidden: %s", video["id"], exc)
            continue
        logger.info("Hidden %s: %s", video["id"], video["title"])
        hidden.append(video["id"])

    # Every video of the channel goes into the report, not only the
    # ones that were picked. A person who wants to know why a video
    # was left alone has to see its view count and its age.
    moment = datetime.now(timezone.utc)
    inventory = []
    for video in videos:
        age = age_days(video, moment)
        inventory.append(
            {
                "id": video.get("id", ""),
                "title": str((video.get("snippet") or {}).get("title") or ""),
                "views": view_count(video),
                "age_days": round(age, 1) if age is not None else None,
                "privacy": str((video.get("status") or {}).get("privacyStatus") or ""),
            }
        )
    inventory.sort(key=lambda item: item["views"])

    args.report.parent.mkdir(parents=True, exist_ok=True)
    args.report.write_text(
        json.dumps(
            {
                "channel": args.channel,
                "checked": len(videos),
                "max_views": args.max_views,
                "min_age_days": args.min_age_days,
                "applied": args.apply,
                "unwatched": found,
                "hidden": hidden,
                "inventory": inventory,
            },
            indent=2,
            ensure_ascii=False,
        )
        + "\n",
        encoding="utf-8",
    )
    if args.apply:
        print(f"{len(hidden)} video(s) hidden.")
    else:
        print(f"{len(found)} video(s) would be hidden. Use --apply to hide them.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
