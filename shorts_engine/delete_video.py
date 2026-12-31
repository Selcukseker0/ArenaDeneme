"""Delete a video from the channel.

Deleting is the last resort. A video that can be hidden is hidden
instead, because hiding can be undone. A video is deleted only when it
cannot be shown to anyone in its current form and it would be published
again in a correct form.

The tool says what it is about to delete before it does it, so a wrong
video id is caught before the video is gone.

Usage:

    python -m shorts_engine.delete_video --video-id 4Z6PW-Xgkug
    python -m shorts_engine.delete_video --video-id 4Z6PW-Xgkug --yes
"""

from __future__ import annotations

import argparse
import json
from dataclasses import replace
from pathlib import Path
from typing import Any

from shorts_engine.config import load_settings
from shorts_engine.services.youtube_client import (
    MANAGE_SCOPES,
    build_youtube_service,
)


def video_summary(service: Any, video_id: str) -> dict[str, Any]:
    """What is known about the video before it is deleted."""
    response = (
        service.videos()
        .list(part="snippet,status", id=video_id)
        .execute()
    )
    items = response.get("items") or []
    if not items:
        return {"id": video_id, "found": False}
    item = items[0]
    snippet = item.get("snippet") or {}
    status = item.get("status") or {}
    return {
        "id": item.get("id", video_id),
        "found": True,
        "title": snippet.get("title", ""),
        "channel_id": snippet.get("channelId", ""),
        "privacy_status": status.get("privacyStatus", ""),
        "published_at": snippet.get("publishedAt", ""),
        "views": (item.get("statistics") or {}).get("viewCount", ""),
    }


def delete_video(service: Any, video_id: str) -> bool:
    """Remove the video from the channel for good."""
    service.videos().delete(id=video_id).execute()
    return True


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Delete a video from the channel.",
    )
    parser.add_argument("--token-path", type=Path, default=None)
    parser.add_argument("--video-id", default="", help="The video to delete.")
    parser.add_argument(
        "--yes",
        action="store_true",
        help="Do not ask for a second confirmation.",
    )
    args = parser.parse_args()

    if not args.video_id:
        parser.error("Give --video-id.")

    settings = load_settings()
    if args.token_path:
        settings = replace(settings, token_path=args.token_path)
    service = build_youtube_service(settings, scopes=MANAGE_SCOPES)

    summary = video_summary(service, args.video_id)
    print(json.dumps(summary, indent=2, ensure_ascii=False))
    if not summary.get("found"):
        print("There is no such video on this channel. Nothing was deleted.")
        return 1

    if not args.yes:
        answer = input(
            f"Delete '{summary.get('title', '')}' ({summary.get('id')}) for good? [y/N] "
        )
        if answer.strip().lower() not in {"y", "yes"}:
            print("Nothing was deleted.")
            return 0

    delete_video(service, args.video_id)
    print(f"Video {args.video_id} deleted.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
