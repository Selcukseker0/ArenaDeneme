"""Automatic queue uploader for Orbit Quiz Shorts.

Picks the next unuploaded pack JSON for the requested channel (`tr` or `en`),
renders it via `shorts_engine.orbit_quiz`, uploads it to YouTube, and records
it in `shorts_engine/upload_history.json` so the same pack is never posted twice.
"""
from __future__ import annotations

import argparse
import json
import logging
from dataclasses import replace
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from shorts_engine.config import load_settings
from shorts_engine.orbit_quiz import _default_upload_metadata, load_quiz_specs, render_orbit_quiz_pack
from shorts_engine.services.youtube_client import upload_video

logger = logging.getLogger(__name__)

DEFAULT_HISTORY_PATH = Path("shorts_engine/upload_history.json")
PACKS_ROOT = Path("shorts_engine/examples/packs")


def load_history(path: Path) -> dict[str, list[dict[str, Any]]]:
    if not path.exists():
        return {}
    data = json.loads(path.read_text(encoding="utf-8"))
    return data if isinstance(data, dict) else {}


def save_history(path: Path, history: dict[str, list[dict[str, Any]]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(history, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def list_packs(channel: str) -> list[Path]:
    folder = PACKS_ROOT / "en" if channel == "en" else PACKS_ROOT
    return sorted(p for p in folder.glob("*.json") if p.is_file())


def pick_next_pack(channel: str, history: dict[str, list[dict[str, Any]]]) -> Path | None:
    done = {entry["pack"] for entry in history.get(channel, []) if isinstance(entry, dict) and "pack" in entry}
    for pack in list_packs(channel):
        rel = pack.as_posix()
        if rel not in done:
            return pack
    return None


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Upload the next unuploaded Orbit Quiz pack.")
    parser.add_argument("--channel", choices=["tr", "en"], default="tr")
    parser.add_argument("--privacy", choices=["public", "private", "unlisted"], default="public")
    parser.add_argument("--token-path", type=Path, default=None, help="Override YOUTUBE_TOKEN_PATH.")
    parser.add_argument("--history", type=Path, default=DEFAULT_HISTORY_PATH)
    parser.add_argument("--dry-run", action="store_true", help="Print the next pack without rendering/uploading.")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s | %(levelname)-7s | %(message)s")

    history = load_history(args.history)
    pack = pick_next_pack(args.channel, history)
    if pack is None:
        logger.warning("No unuploaded packs left for channel=%s. Add more JSON packs to continue.", args.channel)
        return 0

    logger.info("Next pack for channel=%s: %s", args.channel, pack.as_posix())
    if args.dry_run:
        return 0

    specs = load_quiz_specs(pack)
    out = Path("shorts_engine/output") / f"auto_{args.channel}_{pack.stem}.mp4"
    render_orbit_quiz_pack(specs, out)

    cfg = load_settings()
    if args.token_path is not None:
        cfg = replace(cfg, token_path=args.token_path)
    cfg = replace(cfg, youtube_privacy_status=args.privacy, youtube_contains_synthetic_media=False)

    title, description, tags = _default_upload_metadata(specs, language=args.channel)
    if args.channel == "en":
        cfg = replace(cfg, youtube_default_language="en")
    video_id = upload_video(video_path=out, title=title, description=description, tags=tags, settings=cfg)

    from shorts_engine.services.notifier import send_telegram_upload_alert
    send_telegram_upload_alert(channel=args.channel.upper(), title=title, video_id=video_id)

    history.setdefault(args.channel, []).append(
        {
            "pack": pack.as_posix(),
            "video_id": video_id,
            "uploaded_at": datetime.now(timezone.utc).isoformat(),
        }
    )
    save_history(args.history, history)
    logger.info("Uploaded %s -> https://www.youtube.com/shorts/%s", pack.name, video_id)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
