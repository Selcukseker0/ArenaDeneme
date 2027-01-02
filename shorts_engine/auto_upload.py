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

from shorts_engine.services.history_records import merge_grouped_with_remote
from shorts_engine.config import load_settings
from shorts_engine.qc import VOICE_PACE, check_video
from shorts_engine.validate_packs import check_pack
from shorts_engine.orbit_quiz import (
    _default_upload_metadata,
    load_quiz_specs,
    render_orbit_quiz_pack,
)
from shorts_engine.services.youtube_client import (
    build_youtube_service,
    upload_thumbnail,
    upload_video,
    wait_until_processed,
)
from shorts_engine.thumbnail import render_quiz_thumbnail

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


def is_on_hold(pack: Path) -> bool:
    """Is this pack waiting for its turn to be published?

    A pack can carry ``"hold": true`` while it waits for a decision that
    has not been made yet. The Turkish channel uses this while the
    title format is being measured: a pack published before the
    measurement is over would put a third title format on the channel
    and the result would no longer mean anything.

    A pack that cannot be read is not on hold. It is broken, and the
    quality gate will say so instead of this.
    """
    try:
        data = json.loads(pack.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return False
    return bool(isinstance(data, dict) and data.get("hold"))


def pick_next_pack(channel: str, history: dict[str, list[dict[str, Any]]]) -> Path | None:
    done = {entry["pack"] for entry in history.get(channel, []) if isinstance(entry, dict) and "pack" in entry}
    for pack in list_packs(channel):
        rel = pack.as_posix()
        if rel not in done and not is_on_hold(pack):
            return pack
    return None


def _quiz_thumbnail_hint(spec: Any, language: str = "tr") -> str:
    """Build the teaser line for the quiz thumbnail.

    It must be a *clue*, never the answer: putting the answer on the
    thumbnail burns the video's payoff and hurts watch-through.
    """
    prefix = "CLUE" if language == "en" else "İPUCU"
    node = spec.nodes[0] if spec.nodes else None
    if node is not None:
        clue = " • ".join(part for part in (node.label, node.sublabel) if part)
        if clue:
            return f"{prefix}: {clue}"
    question = (spec.question or "").strip()
    if question:
        return f"{prefix}: {question}"
    return ""


def _voice_overlaps(video_path: Path) -> list[str]:
    """The lines of the narration that are spoken at the same time."""
    sidecar = video_path.with_suffix(".voice.json")
    if not sidecar.exists():
        return []
    try:
        report = json.loads(sidecar.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return []
    lines = report.get("lines")
    if not isinstance(lines, list):
        return []

    timed = sorted(
        (line for line in lines if isinstance(line, dict) and line.get("duration_s")),
        key=lambda line: float(line.get("start_s", 0.0)),
    )
    overlaps: list[str] = []
    for earlier, later in zip(timed, timed[1:]):
        start = float(later.get("start_s", 0.0))
        end = float(earlier.get("start_s", 0.0)) + float(earlier.get("duration_s", 0.0))
        if start < end - 0.05:
            overlaps.append(
                f"the {earlier.get('kind', '?')} line and the "
                f"{later.get('kind', '?')} line are spoken at the same time"
            )

    # A line that is far shorter than its words was cut off.
    language = str(report.get("language") or "tr").lower() or "tr"
    padding, rate = VOICE_PACE.get(language, VOICE_PACE["tr"])
    for line in lines:
        if not isinstance(line, dict):
            continue
        try:
            duration = float(line.get("duration_s", 0.0))
        except (TypeError, ValueError):
            continue
        text = str(line.get("text", ""))
        expected = padding + len(text.split()) / rate
        if duration > 0 and expected > 2.0 and len(text.split()) >= 5 and duration < expected * 0.45:
            overlaps.append(
                f"the {line.get('kind', '?')} line was cut off "
                f"({duration:.1f}s for {len(text.split())} words)"
            )
    return overlaps


def _voice_lines(video_path: Path) -> list[dict[str, Any]]:
    """What the voice said, as the narrator wrote it down."""
    sidecar = video_path.with_suffix(".voice.json")
    if not sidecar.exists():
        return []
    try:
        report = json.loads(sidecar.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return []
    lines = report.get("lines")
    return lines if isinstance(lines, list) else []


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Upload the next unuploaded Orbit Quiz pack.")
    parser.add_argument("--channel", choices=["tr", "en"], default="tr")
    parser.add_argument("--privacy", choices=["public", "private", "unlisted"], default="public")
    parser.add_argument("--token-path", type=Path, default=None, help="Override YOUTUBE_TOKEN_PATH.")
    parser.add_argument("--history", type=Path, default=DEFAULT_HISTORY_PATH)
    parser.add_argument("--dry-run", action="store_true", help="Print the next pack without rendering/uploading.")
    parser.add_argument(
        "--render-only",
        action="store_true",
        help="Render the next video and stop; do not upload it.",
    )
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s | %(levelname)-7s | %(message)s")

    history = load_history(args.history)
    # Another run of this channel may be working right now. What it has
    # already reserved is on the branch, so the pack it picked is not
    # picked again. The records of the branch are only used to choose;
    # they are not written into the local file, because that file is the
    # one that gets pushed, and a reservation that belongs to another
    # run must not be dropped by it.
    known = merge_grouped_with_remote(history, args.history)
    pack = pick_next_pack(args.channel, known)
    if pack is None:
        logger.warning("No unuploaded packs left for channel=%s. Add more JSON packs to continue.", args.channel)
        return 0

    logger.info("Next pack for channel=%s: %s", args.channel, pack.as_posix())
    if args.dry_run:
        return 0

    # The pack is checked before it is drawn. A pack with a mistake in
    # it is a mistake that would land on the channel.
    pack_report = check_pack(pack)
    for problem in pack_report.problems:
        print(f"{pack.as_posix()}: {problem}")
    if pack_report.errors:
        logger.error(
            "%s has %d error(s) and is not published.",
            pack.name,
            len(pack_report.errors),
        )
        return 1

    specs = load_quiz_specs(pack)
    out = Path("shorts_engine/output") / f"auto_{args.channel}_{pack.stem}.mp4"
    render_orbit_quiz_pack(specs, out)

    if args.render_only:
        from shorts_engine.preview import preview_ready

        return preview_ready(out, pack.as_posix())

    cfg = load_settings()
    if args.token_path is not None:
        cfg = replace(cfg, token_path=args.token_path)
    cfg = replace(cfg, youtube_privacy_status=args.privacy, youtube_contains_synthetic_media=False)

    # The finished file is read once more. Nothing goes up that has not
    # passed this gate.
    expect_narration = bool(getattr(specs[0], "voice", None))
    video_report = check_video(
        out,
        ffmpeg_binary=cfg.ffmpeg_binary,
        ffprobe_binary=cfg.ffprobe_binary,
        expect_narration=expect_narration,
    )
    print(video_report.summary())
    for problem in video_report.problems:
        print(f"  {problem}")
    # The report is kept in the repository, so a run that stops at the
    # gate still leaves a record of what was wrong with the file.
    qc_report_path = Path("shorts_engine/last_qc_report.json")
    qc_report_path.write_text(
        json.dumps(
            {
                "pack": pack.as_posix(),
                "video": out.as_posix(),
                "summary": video_report.summary(),
                "duration_s": round(video_report.duration_s, 2),
                "width": video_report.width,
                "height": video_report.height,
                "fps": video_report.fps,
                "narrated": video_report.narrated,
                "mean_volume_db": video_report.mean_volume_db,
                "voice_lines": _voice_lines(out),
                "problems": [str(p) for p in video_report.problems],
            },
            ensure_ascii=False,
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
    # Two voices at once are heard as one garbled voice. A video whose
    # lines talk over each other is not ready to be published.
    overlaps = _voice_overlaps(out)
    for overlap in overlaps:
        logger.error("%s: %s", out.name, overlap)

    if video_report.errors or overlaps:
        logger.error(
            "%s did not pass the quality gate and is not published.",
            out.name,
        )
        return 1

    title, description, tags = _default_upload_metadata(specs, language=args.channel)
    if args.channel == "en":
        cfg = replace(cfg, youtube_default_language="en")

    # Build the custom thumbnail BEFORE uploading so the poster is ready the
    # moment the video goes live.
    thumb_path = Path("shorts_engine/output") / f"auto_{args.channel}_{pack.stem}_thumb.jpg"
    first = specs[0]
    hook_text = (first.hook or first.cta or first.title).strip()
    render_quiz_thumbnail(
        output_path=thumb_path,
        hook=hook_text,
        series=(first.series.split("•")[0].strip() if first.series else ""),
        answer_hint=_quiz_thumbnail_hint(first, language=args.channel),
        language=args.channel,
    )

    # Reserve the pack BEFORE uploading. If the runner dies between the
    # upload and the history commit, the reservation still prevents the same
    # pack from being published a second time on the next run.
    history.setdefault(args.channel, []).append(
        {
            "pack": pack.as_posix(),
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

        # YouTube rejects thumbnails while the asset is still transcoding.
        wait_until_processed(video_id, cfg, youtube_service=service)
        upload_thumbnail(video_id, thumb_path, youtube_service=service, settings=cfg)
    except Exception:
        # Nothing was published, so release the reservation and let a later
        # run retry this pack.
        history[args.channel] = [
            entry for entry in history.get(args.channel, []) if entry.get("pack") != pack.as_posix()
        ]
        save_history(args.history, history)
        raise

    history[args.channel][-1] = {
        "pack": pack.as_posix(),
        "video_id": video_id,
        "state": "uploaded",
        "uploaded_at": datetime.now(timezone.utc).isoformat(),
    }
    save_history(args.history, history)

    from shorts_engine.services.notifier import send_telegram_upload_alert
    try:
        send_telegram_upload_alert(channel=args.channel.upper(), title=title, video_id=video_id)
    except Exception as exc:
        logger.warning("Telegram alert skipped: %s", exc)

    logger.info("Uploaded %s -> https://www.youtube.com/shorts/%s", pack.name, video_id)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
