"""Automatic queue uploader for Chat Story mini-series Shorts.

Tracks uploaded episodes in `shorts_engine/chat_upload_history.json` so each
episode is posted exactly once in chronological order:
  daire4/part1..4 -> son_durak/part1..5 -> asansor/part1..5
"""
from __future__ import annotations

import argparse
import json
import logging
from dataclasses import replace
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from shorts_engine.chat_story import load_chat_story, render_chat_story
from shorts_engine.config import load_settings
from shorts_engine.services.youtube_client import upload_video

logger = logging.getLogger(__name__)

SERIES_ROOT = Path("shorts_engine/examples/chat_series")
SERIES_ORDER = ("daire4", "son_durak", "asansor")
DEFAULT_HISTORY_PATH = Path("shorts_engine/chat_upload_history.json")


def load_history(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    data = json.loads(path.read_text(encoding="utf-8"))
    return data if isinstance(data, list) else []


def save_history(path: Path, history: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(history, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def list_episodes() -> list[Path]:
    episodes: list[Path] = []
    for series in SERIES_ORDER:
        folder = SERIES_ROOT / series
        if folder.is_dir():
            episodes.extend(sorted(folder.glob("*.json")))
    return episodes


def pick_next_episode(history: list[dict[str, Any]]) -> Path | None:
    done = {entry["episode"] for entry in history if isinstance(entry, dict) and "episode" in entry}
    for ep in list_episodes():
        if ep.as_posix() not in done:
            return ep
    return None


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Render and upload the next Chat Story episode.")
    parser.add_argument("--privacy", choices=["public", "private", "unlisted"], default="public")
    parser.add_argument("--token-path", type=Path, default=Path("shorts_engine/token_story.json"))
    parser.add_argument("--history", type=Path, default=DEFAULT_HISTORY_PATH)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s | %(levelname)-7s | %(message)s")

    history = load_history(args.history)
    ep = pick_next_episode(history)
    if ep is None:
        logger.warning("No unuploaded Chat Story episodes left.")
        return 0

    logger.info("Next Chat Story episode: %s", ep.as_posix())
    if args.dry_run:
        return 0

    spec = load_chat_story(ep)
    out = Path("shorts_engine/output") / f"auto_chat_{ep.parent.name}_{ep.stem}.mp4"
    render_chat_story(spec, out)

    cfg = load_settings()
    cfg = replace(
        cfg,
        token_path=args.token_path,
        youtube_privacy_status=args.privacy,
        youtube_contains_synthetic_media=False,
    )
    title = f"{spec.hook} #shorts"[:100].strip()
    description = (
        f"{spec.hook}\n{spec.ending}\n\n"
        "Devamı için abone ol ve yorumlarda tahminini yaz!\n\n"
        "#shorts #hikaye #gerilim #mesaj #minidizi"
    )
    tags = ["shorts", "hikaye", "gerilim", "mesaj", "minidizi", "whatsapp"]
    video_id = upload_video(video_path=out, title=title, description=description, tags=tags, settings=cfg)

    from shorts_engine.services.notifier import send_telegram_upload_alert
    send_telegram_upload_alert(channel="TR HİKÂYE", title=title, video_id=video_id)

    history.append(
        {
            "episode": ep.as_posix(),
            "video_id": video_id,
            "uploaded_at": datetime.now(timezone.utc).isoformat(),
        }
    )
    save_history(args.history, history)
    logger.info("Uploaded %s -> https://www.youtube.com/shorts/%s", ep.as_posix(), video_id)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
