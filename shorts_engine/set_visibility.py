"""Change the visibility of a video that was published to the wrong place.

A video that landed on the wrong channel cannot be moved -- YouTube has no
API for that. It can be hidden, and then published again on the right
channel. Hiding means ``private``: recoverable, and never a permanent
deletion.

Usage:

    python -m shorts_engine.set_visibility --video-id E3_o-DIzKCs --private
    python -m shorts_engine.set_visibility --video-id E3_o-DIzKCs --public
    python -m shorts_engine.set_visibility --list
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

VISIBILITIES = ("public", "private", "unlisted")


def change_visibility(
    service: Any,
    video_id: str,
    visibility: str,
) -> dict[str, Any]:
    """Set one video's visibility and report what the API answered."""
    response = (
        service.videos()
        .update(part="status", body={"id": video_id, "status": {"privacyStatus": visibility}})
        .execute()
    )
    status = response.get("status") or {}
    return {
        "id": response.get("id", video_id),
        "privacy_status": status.get("privacyStatus", ""),
        "title": (response.get("snippet") or {}).get("title", ""),
    }


def list_videos(service: Any, max_results: int = 50) -> list[dict[str, Any]]:
    """The channel's own uploads with their current visibility."""
    from shorts_engine.services.youtube_client import list_own_videos

    videos = list_own_videos(service, max_results=max_results)
    result: list[dict[str, Any]] = []
    for video in videos:
        snippet = video.get("snippet") or {}
        status = video.get("status") or {}
        result.append(
            {
                "id": video.get("id", ""),
                "title": snippet.get("title", ""),
                "privacy_status": status.get("privacyStatus", ""),
            }
        )
    return result


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Change the visibility of a video on the channel.",
    )
    parser.add_argument("--token-path", type=Path, default=None)
    parser.add_argument("--video-id", default="", help="The video to change.")
    parser.add_argument(
        "--private",
        dest="visibility",
        action="store_const",
        const="private",
        help="Hide the video (recoverable, never a deletion).",
    )
    parser.add_argument(
        "--public",
        dest="visibility",
        action="store_const",
        const="public",
        help="Make the video public.",
    )
    parser.add_argument(
        "--unlisted",
        dest="visibility",
        action="store_const",
        const="unlisted",
        help="Make the video unlisted.",
    )
    parser.add_argument(
        "--list",
        action="store_true",
        help="List the channel's own videos with their visibility.",
    )
    args = parser.parse_args()

    settings = load_settings()
    if args.token_path:
        settings = replace(settings, token_path=args.token_path)
    service = build_youtube_service(settings, scopes=MANAGE_SCOPES)

    if args.list:
        for video in list_videos(service):
            print(
                f"  {video['privacy_status']:9} {video['id']:14} {video['title'][:70]}"
            )
        return 0

    if not args.video_id or not args.visibility:
        parser.error("Give --video-id and one of --private/--public/--unlisted.")

    result = change_visibility(service, args.video_id, args.visibility)
    print(json.dumps(result, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
