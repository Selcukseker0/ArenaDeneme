"""Check that the video a run published can be seen by anybody.

The upload answers with a video id and nothing more. Whether the video
really reached the channel, really is public and really carries its
title is only known by asking YouTube the way a viewer would ask.

This reads the newest entry of the channel's history and checks that
video. The history is where the run wrote the id it was given, so the
newest entry with a video id is the one this run published.

Usage::

    python scripts/check_published_video.py --history shorts_engine/canvas_upload_history.json
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from scripts.check_public_video import check  # noqa: E402


def newest_video(history_path: Path) -> tuple[str, str | None]:
    """The id of the video the last run published, and its title if known."""
    if not history_path.exists():
        return "", None
    try:
        entries = json.loads(history_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return "", None
    if not isinstance(entries, list):
        return "", None
    for entry in reversed(entries):
        if not isinstance(entry, dict):
            continue
        video_id = str(entry.get("video_id") or "").strip()
        if not video_id or video_id == "-":
            continue
        title = entry.get("title")
        return video_id, str(title) if title else None
    return "", None


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--history",
        required=True,
        type=Path,
        help="The upload history of the channel.",
    )
    args = parser.parse_args(argv)

    video_id, title = newest_video(args.history)
    if not video_id:
        print(
            f"::notice::{args.history} holds no published video; nothing to check."
        )
        return 0

    problems = check(video_id, title)
    if problems:
        for problem in problems:
            print(f"::error::{problem}", file=sys.stderr)
        return 1
    print(f"The video {video_id} is public and can be seen by anybody.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
