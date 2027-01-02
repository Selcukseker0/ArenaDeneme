"""Hide the videos nobody watched.

This is a tool for the **animation channel**. A drawing that nobody
opened is a broken drawing, a copy of the one before it, or a video
that promised something it did not show; such a video takes up a
place on the channel and tells a viewer that the channel is not worth
watching.

It is **not** a tool for the quiz, story or data channels. A quiz
video that nobody opened is not a broken quiz: it is a narrow topic
that found its audience slowly, or it simply arrived at a wrong
hour. Hiding such a video takes good content off the channel for
nothing, so those channels are left alone.

A video is hidden, not deleted. `private` can be undone, and every
video that was hidden is written down in `hidden_videos.json`, so
that anything can be found and put back with `--restore`.

What counts as "nobody watched" is decided by two numbers: how many
views a video has, and how old it is. A video that was published an
hour ago has not been given a chance yet, so it is left alone. A video
that is three days old and has four views was seen by nobody.

Usage::

    python -m shorts_engine.hide_unwatched --channel canvas --apply
    python -m shorts_engine.hide_unwatched --channel tr --restore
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

# The written record of what was hidden, so that it can be found and
# put back.
HIDDEN_PATH = Path("shorts_engine/hidden_videos.json")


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


def read_hidden() -> list[dict[str, Any]]:
    """The videos that were hidden before."""
    if not HIDDEN_PATH.exists():
        return []
    try:
        data = json.loads(HIDDEN_PATH.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return []
    entries = data.get("hidden") if isinstance(data, dict) else data
    return [entry for entry in (entries or []) if isinstance(entry, dict)]


def write_hidden(entries: list[dict[str, Any]]) -> None:
    """Keep the written record of what was hidden."""
    HIDDEN_PATH.parent.mkdir(parents=True, exist_ok=True)
    HIDDEN_PATH.write_text(
        json.dumps(
            {
                "note": (
                    "The videos that the unwatched-run hid. The list is kept so "
                    "that anything that was hidden can be found and put back. "
                    "Only the animation channel is meant to be cleaned this way; "
                    "a quiz video that nobody opened is not a broken drawing."
                ),
                "hidden": entries,
            },
            indent=2,
            ensure_ascii=False,
        )
        + "\n",
        encoding="utf-8",
    )


def restore(service: Any, report_path: Path, channel: str = "") -> int:
    """Put back the videos of this channel that were hidden before.

    A video that was hidden by mistake has to come back. The written
    record says which ones those are, and the video keeps its place on
    the channel either way.

    Every channel has its own token and manages its own videos, so
    only the videos of the channel that is being asked about are put
    back. One run cannot undo another channel's work.
    """
    entries = read_hidden()
    if channel:
        entries = [entry for entry in entries if entry.get("channel") == channel]
    if not entries:
        print("No video of this channel was hidden before, so there is nothing to put back.")
        return 0

    restored: list[str] = []
    failed: list[str] = []
    for entry in entries:
        video_id = str(entry.get("id") or "")
        if not video_id:
            continue
        try:
            change_visibility(service, video_id, "public")
        except Exception as exc:  # noqa: BLE001 - one failure must not stop the rest
            logger.error("The video %s could not be put back: %s", video_id, exc)
            failed.append(video_id)
            continue
        logger.info("Put back %s: %s", video_id, entry.get("title", ""))
        restored.append(video_id)

    # The record keeps only what is still hidden.
    still_hidden = [entry for entry in read_hidden() if entry.get("id") not in restored]
    write_hidden(still_hidden)

    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text(
        json.dumps(
            {
                "channel": channel,
                "restored": restored,
                "failed": failed,
                "kept_hidden": still_hidden,
            },
            indent=2,
            ensure_ascii=False,
        )
        + "\n",
        encoding="utf-8",
    )
    print(f"{len(restored)} video(s) put back. {len(failed)} could not be put back.")
    return 0 if not failed else 1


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
        "--restore",
        action="store_true",
        help="Put back the videos that were hidden before, and stop.",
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

    if args.restore:
        return restore(service, args.report, args.channel)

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

    # Everything that was hidden is written down, so that a video
    # that was hidden by mistake can be found and put back.
    if hidden:
        record = read_hidden()
        known = {str(entry.get("id")) for entry in record}
        for video in found:
            if video["id"] in hidden and video["id"] not in known:
                record.append(
                    {
                        "channel": args.channel,
                        "id": video["id"],
                        "title": video["title"],
                    }
                )
        write_hidden(record)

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
