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

from shorts_engine.services.history_records import merge_with_remote
from shorts_engine.chat_story import load_chat_story, render_chat_story
from shorts_engine.config import load_settings
from shorts_engine.qc import MIN_MEAN_VOLUME_DB_QUIET, check_video
from shorts_engine.services.youtube_client import (
    build_youtube_service,
    upload_thumbnail,
    upload_video,
    wait_until_processed,
)
from shorts_engine.thumbnail import render_story_thumbnail

logger = logging.getLogger(__name__)

SERIES_ROOT = Path("shorts_engine/examples/chat_series")
# The order the channel is fed in. A folder that is not named here is
# never picked up, so a new series has to be added to this tuple or it
# silently stays on the shelf.
SERIES_ORDER = ("standalone", "kapi_goruntusu", "daire4", "son_durak", "asansor")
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


def episode_title(spec: Any) -> str:
    """The title a Chat Story episode is uploaded with.

    The series counter is deliberately left out: "13. KAT — BÖLÜM 3/5" is
    an archive entry, not a headline. The hook leads instead. The title
    fixer uses this same function, so a fixed video looks exactly like a
    fresh upload.
    """
    title = (spec.title or spec.hook)[:100].strip()
    if not title.endswith("#shorts"):
        title = f"{title} #shorts"
    return title[:100].strip()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Render and upload the next Chat Story episode.")
    parser.add_argument("--privacy", choices=["public", "private", "unlisted"], default="public")
    parser.add_argument("--token-path", type=Path, default=Path("shorts_engine/token_story.json"))
    parser.add_argument("--history", type=Path, default=DEFAULT_HISTORY_PATH)
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument(
        "--render-only",
        action="store_true",
        help="Render the next video and stop; do not upload it.",
    )
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s | %(levelname)-7s | %(message)s")

    history = load_history(args.history)
    # Another run of this channel may be working right now. What it has
    # already reserved is on the branch, so the episode it picked is not
    # picked again. The records of the branch are only used to choose;
    # they are not written into the local file, because that file is the
    # one that gets pushed, and a reservation that belongs to another
    # run must not be dropped by it.
    known = merge_with_remote(history, args.history)
    ep = pick_next_episode(known)
    if ep is None:
        logger.warning("No unuploaded Chat Story episodes left.")
        return 0

    logger.info("Next Chat Story episode: %s", ep.as_posix())
    if args.dry_run:
        return 0

    spec = load_chat_story(ep)
    out = Path("shorts_engine/output") / f"auto_chat_{ep.parent.name}_{ep.stem}.mp4"
    render_chat_story(spec, out)

    if args.render_only:
        from shorts_engine.preview import preview_ready

        return preview_ready(out, ep.as_posix())

    cfg = load_settings()

    # A chat story is a conversation: fifteen seconds of text is a
    # whole episode, and it carries sound effects rather than a voice.
    report = check_video(
        out,
        ffmpeg_binary=cfg.ffmpeg_binary,
        ffprobe_binary=cfg.ffprobe_binary,
        min_duration_s=12.0,
        max_duration_s=40.0,
        min_mean_volume_db=MIN_MEAN_VOLUME_DB_QUIET,
    )
    print(report.summary())
    for problem in report.problems:
        print(f"  {problem}")
    if report.errors:
        logger.error("%s did not pass the quality gate and is not published.", out.name)
        return 1

    cfg = replace(
        cfg,
        token_path=args.token_path,
        youtube_privacy_status=args.privacy,
        youtube_contains_synthetic_media=False,
    )
    title = episode_title(spec)
    description = (
        f"{spec.hook}\n{spec.ending}\n\n"
        "Bu hikâyeyi sonuna kadar izle! Gerilim doruk noktasında. 👇\n"
        "Yorumlarda tahminini yaz, bir sonraki hikâyeyi sen belirle!\n\n"
        "#shorts #hikaye #gerilim #mesaj #minidizi #korku"
    )
    tags = ["shorts", "hikaye", "gerilim", "mesaj", "minidizi", "korku", "hikayevi"]

    # Custom thumbnail: YouTube's auto-picked frame of a chat screen is
    # unreadable, which kills the click-through rate.
    thumb_path = Path("shorts_engine/output") / f"auto_chat_{ep.parent.name}_{ep.stem}_thumb.jpg"
    first_incoming = next(
        (m.text for m in spec.messages if m.sender == "them"),
        "",
    )
    first_reply = next(
        (m.text for m in spec.messages if m.sender == "me"),
        "",
    )
    render_story_thumbnail(
        output_path=thumb_path,
        hook=spec.hook,
        contact_name=spec.contact_name,
        teaser=spec.teaser or spec.ending,
        first_message=first_incoming,
        reply_message=first_reply,
    )

    # Reserve the episode BEFORE uploading. If the runner dies between the
    # upload and the history commit, the reservation still prevents the same
    # episode from being published a second time on the next run.
    history.append(
        {
            "episode": ep.as_posix(),
            "video_id": "",
            "state": "reserved",
            "uploaded_at": datetime.now(timezone.utc).isoformat(),
        }
    )
    save_history(args.history, history)

    try:
        service = build_youtube_service(cfg)
        video_id = upload_video(
            video_path=out,
            title=title,
            description=description,
            tags=tags,
            settings=cfg,
            youtube_service=service,
        )

        wait_until_processed(video_id, cfg, youtube_service=service)
        upload_thumbnail(video_id, thumb_path, youtube_service=service, settings=cfg)
    except Exception:
        # Nothing was published: release the reservation so a later run retries.
        history = [
            entry for entry in history if entry.get("episode") != ep.as_posix()
        ]
        save_history(args.history, history)
        raise

    history[-1] = {
        "episode": ep.as_posix(),
        "video_id": video_id,
        "state": "uploaded",
        "uploaded_at": datetime.now(timezone.utc).isoformat(),
    }
    save_history(args.history, history)

    from shorts_engine.services.notifier import send_telegram_upload_alert
    try:
        send_telegram_upload_alert(channel="TR HİKÂYE", title=title, video_id=video_id)
    except Exception as exc:
        logger.warning("Telegram alert skipped: %s", exc)
    logger.info("Uploaded %s -> https://www.youtube.com/shorts/%s", ep.as_posix(), video_id)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
