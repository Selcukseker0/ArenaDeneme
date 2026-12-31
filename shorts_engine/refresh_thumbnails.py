"""Give the published videos a new thumbnail.

A thumbnail is a picture of the channel, not a picture of one video. When
the wording on it changes — a line that was in the wrong language, a new
brand name — every video on that channel carries the old wording until
they are all refreshed.

This finds the videos that are already published, draws the thumbnail
they should have, and puts it on them. The videos themselves are not
touched: only the picture next to the title.

Usage:
    python -m shorts_engine.refresh_thumbnails --channel en-data --apply
"""

from __future__ import annotations

import argparse
import json
import logging
from dataclasses import replace
from pathlib import Path
from typing import Any

from shorts_engine.config import load_settings
from shorts_engine.services.youtube_client import build_youtube_service, upload_thumbnail
from shorts_engine.thumbnail import (
    render_data_thumbnail,
    render_quiz_thumbnail,
    render_story_thumbnail,
)

logger = logging.getLogger(__name__)

ROOT = Path(__file__).resolve().parent.parent

CHANNELS: dict[str, dict[str, Any]] = {
    "en-data": {
        "token": "shorts_engine/token_uk.json",
        "history": "shorts_engine/data_upload_history.json",
        "renderer": "data",
        "language": "en",
    },
    "tr": {
        "token": "shorts_engine/token.json",
        "history": "shorts_engine/upload_history.json",
        "renderer": "quiz",
        "language": "tr",
    },
    "tr-story": {
        "token": "shorts_engine/token_story.json",
        "history": "shorts_engine/chat_upload_history.json",
        "renderer": "story",
        "language": "tr",
    },
}


def load_records(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    data = json.loads(path.read_text(encoding="utf-8"))
    if isinstance(data, list):
        return [item for item in data if isinstance(item, dict)]
    if isinstance(data, dict):
        flat: list[dict[str, Any]] = []
        for value in data.values():
            if isinstance(value, list):
                flat.extend(item for item in value if isinstance(item, dict))
        return flat
    return []


def _key_of(entry: dict[str, Any]) -> str:
    for field in ("key", "pack", "episode", "folder"):
        value = entry.get(field)
        if isinstance(value, str):
            return value
    return ""


def _title_of(entry: dict[str, Any]) -> str:
    title = entry.get("title")
    return str(title) if title else ""


def _video_id_of(entry: dict[str, Any]) -> str:
    for field in ("video_id", "replaced_by"):
        value = entry.get(field)
        if isinstance(value, str) and value:
            return value
    return ""


def build_thumbnail(
    channel: str,
    entry: dict[str, Any],
    output_path: Path,
) -> Path | None:
    """Draw the thumbnail a published video should have."""
    settings = CHANNELS[channel]
    key = _key_of(entry)
    title = _title_of(entry)
    if not key or not title:
        return None

    if settings["renderer"] == "data":
        return render_data_thumbnail(
            output_path,
            title.replace(" #shorts", ""),
            accent=(56, 189, 248),
            language=settings["language"],
        )
    if settings["renderer"] == "quiz":
        return render_quiz_thumbnail(output_path, title=title)
    return render_story_thumbnail(output_path, title=title)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--channel", choices=sorted(CHANNELS), default="en-data")
    parser.add_argument("--token-path", type=Path, default=None)
    parser.add_argument("--history", type=Path, default=None)
    parser.add_argument("--apply", action="store_true", help="Write the new thumbnails.")
    args = parser.parse_args(argv)

    logging.basicConfig(level=logging.INFO, format="%(message)s")

    settings_conf = CHANNELS[args.channel]
    token_path = args.token_path or ROOT / str(settings_conf["token"])
    history_path = args.history or ROOT / str(settings_conf["history"])

    entries = load_records(history_path)
    if not entries:
        print(f"{args.channel}: nothing has been published yet.")
        return 0

    cfg = load_settings()
    cfg = replace(cfg, token_path=token_path)

    out_dir = ROOT / "shorts_engine" / "output" / "thumbs"
    out_dir.mkdir(parents=True, exist_ok=True)

    service = None
    changed = 0
    for entry in entries:
        video_id = _video_id_of(entry)
        if not video_id:
            continue
        thumb = build_thumbnail(args.channel, entry, out_dir / f"{video_id}.jpg")
        if thumb is None:
            continue
        if not args.apply:
            print(f"[preview] {video_id} -> {thumb.name}")
            continue
        if service is None:
            service = build_youtube_service(cfg)
        if upload_thumbnail(video_id, thumb, youtube_service=service, settings=cfg):
            changed += 1
            print(f"[ok] {video_id} thumbnail refreshed.")
        else:
            print(f"[warn] {video_id} thumbnail was not accepted.")

    if args.apply:
        print(f"{changed} thumbnail(s) refreshed on {args.channel}.")
    else:
        print("Nothing was changed. Run again with --apply to write them.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
