"""Report how each video of a channel is actually performing.

A view count on its own says nothing. A hundred views is a disaster on a
channel that averages ten thousand and a triumph on a channel that
averages forty. The only meaningful yardstick is the channel's own
median, so this tool computes it and compares every video against it.

The report also separates the two failure modes that need opposite
answers:

``under-performer``
    Shown plenty, watched briefly. The packaging or the opening failed.
``unseen``
    Barely shown at all. The topic or the channel's fit is the problem,
    and no amount of re-titling will fix it.

Hiding a video does not make the channel grow — YouTube's own guidance
is to keep videos public or unlist them rather than delete them — so
this tool reports, it does not hide anything. The decision belongs to
the creator.

Cost: one ``videos.list`` call per 50 videos plus the playlist walk,
which is a handful of quota units and no money at all.
"""

from __future__ import annotations

import argparse
import json
import logging
import statistics
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from shorts_engine.channel_registry import required_scopes
from shorts_engine.config import load_settings
from shorts_engine.services.youtube_client import (
    MANAGE_SCOPES,
    build_youtube_service,
    list_own_videos,
)
from shorts_engine.token_utils import parse_token_text
from shorts_engine.token_utils import token_fingerprint as token_fingerprint_of

logger = logging.getLogger(__name__)

# The fields the report needs. ``contentDetails`` carries the duration,
# ``statistics`` the counters, ``status`` the visibility.
LIST_FIELDS = "items(id,snippet(publishedAt,title),contentDetails(duration),statistics(viewCount,likeCount,commentCount),status(privacyStatus))"


def privacy_status(video: dict[str, Any]) -> str:
    """Current visibility of the video."""
    return str((video.get("status") or {}).get("privacyStatus") or "").lower()


def view_count(video: dict[str, Any]) -> int:
    """Number of views, or 0 when the statistics are missing."""
    raw = (video.get("statistics") or {}).get("viewCount")
    try:
        return int(raw)
    except (TypeError, ValueError):
        return 0


def like_count(video: dict[str, Any]) -> int:
    """Number of likes, or 0 when the statistics are missing."""
    raw = (video.get("statistics") or {}).get("likeCount")
    try:
        return int(raw)
    except (TypeError, ValueError):
        return 0


def comment_count(video: dict[str, Any]) -> int:
    """Number of comments, or 0 when the statistics are missing."""
    raw = (video.get("statistics") or {}).get("commentCount")
    try:
        return int(raw)
    except (TypeError, ValueError):
        return 0


def duration_seconds(video: dict[str, Any]) -> int:
    """Length of the video in seconds.

    YouTube reports ISO 8601 durations (``PT1M32S``); a missing or
    malformed value counts as zero rather than breaking the report.
    """
    raw = str((video.get("contentDetails") or {}).get("duration") or "")
    if not raw.startswith("PT"):
        return 0
    total = 0
    number = ""
    for char in raw[2:]:
        if char.isdigit():
            number += char
        elif char == "H":
            total += int(number or 0) * 3600
            number = ""
        elif char == "M":
            total += int(number or 0) * 60
            number = ""
        elif char == "S":
            total += int(number or 0)
            number = ""
    return total


def parse_iso_duration(raw: str) -> int:
    """Public helper: ISO 8601 duration to seconds."""
    return duration_seconds({"contentDetails": {"duration": raw}})


# A Short is tested on a seed audience over one to three days. A video
# younger than this has not had its test yet, so a low number says nothing
# about it — and a brand new upload is always at zero.
MINIMUM_AGE_DAYS = 2


def age_days(published_at: str, now: datetime | None = None) -> float | None:
    """How old the video is in days, or None when the date is unusable."""
    if not published_at:
        return None
    text = published_at.replace("Z", "+00:00")
    try:
        published = datetime.fromisoformat(text)
    except ValueError:
        return None
    if published.tzinfo is None:
        published = published.replace(tzinfo=timezone.utc)
    reference = now or datetime.now(timezone.utc)
    return (reference - published).total_seconds() / 86400.0


def classify(
    views: int,
    median: int,
    likes: int,
    comments: int,
    age: float | None = None,
) -> str:
    """Label one video against the channel's own median.

    ``too-new``
        Published less than two days ago. It has not had its test yet, so
        the number says nothing about it. It is left out of the median too.
    ``winner``
        At or above the median. Keep the format, make more of it.
    ``under-performer``
        Below the median but still watched. The opening or the packaging
        is what failed; a new title or a new hook is worth testing.
    ``unseen``
        Almost no views at all. The topic or the channel fit is the
        problem, and re-packaging will not rescue it.
    ``silent``
        No views and no interaction whatsoever — the video was never
        really put in front of anybody.
    """
    if age is not None and age < MINIMUM_AGE_DAYS:
        return "too-new"
    if median <= 0:
        return "winner" if views > 0 else "silent"
    ratio = views / median
    if ratio >= 1.0:
        return "winner"
    if views == 0 and likes == 0 and comments == 0:
        return "silent"
    if ratio < 0.25:
        return "unseen"
    return "under-performer"


def build_report(
    videos: list[dict[str, Any]],
    channel: str,
) -> dict[str, Any]:
    """Turn the API answer into the report the creator reads.

    Only public videos count towards the median: a private or unlisted
    video is not competing for attention, so including its views would
    make the yardstick wrong.
    """
    rows: list[dict[str, Any]] = []
    for video in videos:
        stats = video.get("statistics") or {}
        rows.append(
            {
                "video_id": video.get("id") or "",
                "title": str((video.get("snippet") or {}).get("title") or ""),
                "published_at": str((video.get("snippet") or {}).get("publishedAt") or ""),
                "visibility": privacy_status(video),
                "duration_s": duration_seconds(video),
                "views": view_count(video),
                "likes": like_count(video),
                "comments": comment_count(video),
            }
        )

    rows.sort(key=lambda row: row["published_at"])

    now = datetime.now(timezone.utc)
    for row in rows:
        age = age_days(row["published_at"], now)
        row["age_days"] = round(age, 1) if age is not None else None

    # Only public videos that have had their test count towards the median.
    # A video that is still private is not competing for attention, and a
    # video from two hours ago has not been measured yet.
    public_views = [
        row["views"]
        for row in rows
        if row["visibility"] == "public"
        and (row["age_days"] is None or row["age_days"] >= MINIMUM_AGE_DAYS)
    ]
    median = int(statistics.median(public_views)) if public_views else 0

    for row in rows:
        row["label"] = classify(
            row["views"],
            median,
            row["likes"],
            row["comments"],
            row["age_days"],
        )
        row["share_of_median"] = (
            round(row["views"] / median, 2) if median else None
        )

    buckets: dict[str, list[dict[str, Any]]] = {}
    for row in rows:
        buckets.setdefault(row["label"], []).append(row)

    return {
        "channel": channel,
        "checked": len(rows),
        "public_videos": len(public_views),
        "median_views": median,
        "total_views": sum(row["views"] for row in rows),
        "counts": {label: len(items) for label, items in sorted(buckets.items())},
        "videos": rows,
    }


def print_report(report: dict[str, Any]) -> None:
    """Show the report as a readable table."""
    median = report["median_views"]
    print("")
    print(f"Kanal: {report['channel']}   video: {report['checked']}   "
          f"medyan izlenme: {median}")
    print("-" * 78)
    print(f"{'etiket':16} {'izlenme':>8} {'oran':>7} {'gun':>5} {'begeni':>7} {'yorum':>6}  başlık")
    print("-" * 92)
    for row in sorted(report["videos"], key=lambda r: -r["views"]):
        share = f"{row['share_of_median']:.2f}x" if row["share_of_median"] else "-"
        age = f"{row['age_days']:.0f}" if row["age_days"] is not None else "-"
        print(
            f"{row['label']:16} {row['views']:>8} {share:>7} {age:>5} "
            f"{row['likes']:>7} {row['comments']:>6}  {row['title'][:38]}"
        )
    print("-" * 78)
    for label, count in report["counts"].items():
        print(f"  {label:16} {count}")
    print("")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--channel",
        required=True,
        help="Channel key, e.g. tr or en.",
    )
    parser.add_argument(
        "--token-path",
        type=Path,
        default=None,
        help="Token file to use. Defaults to the channel's own token.",
    )
    parser.add_argument(
        "--report",
        type=Path,
        default=Path("shorts_engine/performance_report.json"),
        help="Where to write the machine-readable outcome.",
    )
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s | %(levelname)-7s | %(message)s")

    cfg = load_settings()
    if args.token_path is not None:
        from dataclasses import replace

        cfg = replace(cfg, token_path=args.token_path)

    token_scopes: list[str] = []
    token_fingerprint = "-"

    def write_report(report: dict[str, Any]) -> None:
        args.report.parent.mkdir(parents=True, exist_ok=True)
        args.report.write_text(
            json.dumps(report, indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )

    try:
        raw = parse_token_text(cfg.token_path.read_text(encoding="utf-8-sig"))
        token_scopes = list(raw.get("scopes") or [])
        token_fingerprint = token_fingerprint_of(raw)
    except (OSError, ValueError) as exc:
        logger.error("Could not read the token: %s", exc)
        write_report(
            {
                "channel": args.channel,
                "checked": 0,
                "error": f"The token could not be read: {exc}",
                "token_scopes": token_scopes,
                "token_fingerprint": token_fingerprint,
            }
        )
        return 1

    missing = [scope for scope in MANAGE_SCOPES if scope not in token_scopes]
    if missing:
        logger.error("The token is missing %s", ", ".join(missing))
        # Measuring a channel means reading the list of its videos, and
        # that needs the manage scope. A channel that only ever uploads
        # is set up on purpose with the upload scope alone, because
        # asking for more than the channel needs turns a working token
        # into a broken one. So this is not a broken token: the tool
        # asks for something the channel was never given.
        wanted = required_scopes(args.channel)
        if set(wanted) != set(MANAGE_SCOPES):
            logger.error(
                "The %r channel is set up with %s only. Measuring it would "
                "need the manage scope as well, which this channel does "
                "not ask for on purpose. Its videos are checked with "
                "scripts/check_public_video.py instead, which needs no "
                "scope at all.",
                args.channel,
                ", ".join(wanted) or "no scope",
            )
        write_report(
            {
                "channel": args.channel,
                "checked": 0,
                "error": (
                    f"The token is missing {', '.join(missing)}. The "
                    f"{args.channel!r} channel is set up with "
                    f"{', '.join(wanted) or 'no scope'} on purpose, and "
                    "measuring a channel needs the manage scope as well. "
                    "The video is checked with "
                    "scripts/check_public_video.py instead."
                ),
                "token_scopes": token_scopes,
                "token_fingerprint": token_fingerprint,
            }
        )
        return 1

    try:
        service = build_youtube_service(cfg, scopes=MANAGE_SCOPES)
        videos = list_own_videos(service)
    except Exception as exc:  # noqa: BLE001 - the reason is written down
        logger.error("The videos could not be listed: %s", exc)
        write_report(
            {
                "channel": args.channel,
                "checked": 0,
                "error": f"The videos could not be listed: {exc}",
                "token_scopes": token_scopes,
                "token_fingerprint": token_fingerprint,
            }
        )
        return 1

    report = build_report(videos, args.channel)
    report["token_scopes"] = token_scopes
    report["token_fingerprint"] = token_fingerprint

    write_report(report)
    print_report(report)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
