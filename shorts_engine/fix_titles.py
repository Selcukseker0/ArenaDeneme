"""Give uploaded videos the title their pack would produce today.

Older uploads carry a bare series counter (``FUTBOL #1``) as their title.
That is an archive entry rather than a headline, and because the counter was
copied from the pack file, two different packs could end up with the very
same title. The current upload path deliberately keeps the counter out of the
title and leads with the hook instead.

This tool rewrites **only the title**. The description, the tags and every
other snippet field are read back from the API and sent unchanged, and the
visibility is left alone. The new title comes from the very same function
the uploader uses, so a fixed video looks exactly like a fresh upload of the
same pack.
"""

from __future__ import annotations

import argparse
import json
import logging
from pathlib import Path
from typing import Any

from shorts_engine.config import load_settings
from shorts_engine.orbit_quiz import _default_upload_metadata, load_quiz_specs
from shorts_engine.services.youtube_client import MANAGE_SCOPES, build_youtube_service
from shorts_engine.token_utils import parse_token_text
from shorts_engine.token_utils import token_fingerprint as token_fingerprint_of

logger = logging.getLogger(__name__)

# The snippet fields that `videos.update` accepts. Everything else in a
# snippet is marked "Output only." on the Video resource and the API refuses
# the request when one of them is sent back.
WRITABLE_SNIPPET_FIELDS = (
    "title",
    "description",
    "tags",
    "categoryId",
    "defaultLanguage",
    "defaultAudioLanguage",
)


def load_history(path: Path, channel: str) -> list[dict[str, Any]]:
    """Return the upload history of one channel.

    The quiz histories are keyed by channel name, the Chat Story history is
    a plain list. Both shapes are accepted.
    """
    data = json.loads(path.read_text(encoding="utf-8"))
    if isinstance(data, list):
        entries = data
    else:
        entries = data.get(channel, [])
    if not isinstance(entries, list):
        return []
    return [entry for entry in entries if isinstance(entry, dict)]


def expected_title(pack_path: Path, language: str) -> str:
    """The title a fresh upload of this pack would carry."""
    specs = load_quiz_specs(pack_path)
    title, _description, _tags = _default_upload_metadata(specs, language=language)
    return title


def expected_story_title(episode_path: Path) -> str:
    """The title a fresh upload of this episode would carry.

    The same function the uploader uses, so a fixed video looks exactly
    like a fresh one.
    """
    from shorts_engine.auto_chat_upload import episode_title
    from shorts_engine.chat_story import load_chat_story

    return episode_title(load_chat_story(episode_path))


def fetch_snippet(service: Any, video_id: str) -> dict[str, Any] | None:
    """Read the writable fields of one video's snippet.

    Only the fields that may be sent back are requested, so a field the API
    marks as "Output only." can never end up in an update body.
    """
    fields = "items(id,snippet(" + ",".join(WRITABLE_SNIPPET_FIELDS) + "))"
    response = (
        service.videos().list(part="snippet", id=video_id, fields=fields).execute()
    )
    items = response.get("items") or []
    if not items:
        return None
    return items[0].get("snippet") or {}


def build_update_body(snippet: dict[str, Any], title: str, video_id: str) -> dict[str, Any]:
    """Build the update body: the current snippet with only the title changed.

    The API replaces the whole snippet, so every writable field is copied
    back verbatim — otherwise the description and the tags would be cleared
    and the default audio language would fall back to "en-US". Fields the API
    does not return stay absent rather than being sent as an empty string.

    The video id belongs in the body, not in a query parameter: the
    ``videos.update`` method only accepts ``part`` and ``body``.
    """
    updated: dict[str, Any] = {"title": title}
    for field in WRITABLE_SNIPPET_FIELDS:
        if field == "title":
            continue
        if field in snippet:
            updated[field] = snippet[field]
    return {"id": video_id, "snippet": updated}


def fix_titles(
    service: Any,
    channel: str,
    history_path: Path,
    apply_changes: bool,
) -> dict[str, Any]:
    """Check every video of the channel against its pack and fix the titles."""
    entries = load_history(history_path, channel)
    results: list[dict[str, Any]] = []
    errors: list[dict[str, Any]] = []
    changed = 0
    pending = 0

    for entry in entries:
        video_id = entry.get("video_id")
        # A quiz upload points at a pack, a story upload at an episode.
        source = entry.get("pack") or entry.get("episode")
        if not source or not video_id:
            continue
        source_path = Path(str(source))
        if not source_path.is_file():
            logger.warning("Source missing for %s: %s", video_id, source_path)
            results.append(
                {
                    "video_id": video_id,
                    "pack": str(source),
                    "status": "pack-missing",
                }
            )
            continue

        if entry.get("episode"):
            want = expected_story_title(source_path)
        else:
            want = expected_title(source_path, language=channel)
        snippet = fetch_snippet(service, str(video_id))
        if snippet is None:
            logger.warning("Video not found: %s", video_id)
            results.append({"video_id": video_id, "status": "not-found"})
            continue

        current = str(snippet.get("title") or "")
        if current == want:
            results.append(
                {
                    "video_id": video_id,
                    "pack": str(source),
                    "status": "ok",
                    "title": current,
                }
            )
            continue

        logger.info("%s: %r -> %r", video_id, current, want)
        pending += 1
        record = {
            "video_id": video_id,
            "pack": str(source),
            "status": "updated" if apply_changes else "would-update",
            "old_title": current,
            "new_title": want,
        }
        if apply_changes:
            body = build_update_body(snippet, want, str(video_id))
            try:
                service.videos().update(part="snippet", body=body).execute()
            except Exception as exc:  # noqa: BLE001 - one bad video must not stop the rest
                logger.error("%s could not be updated: %s", video_id, exc)
                record["status"] = "error"
                record["error"] = str(exc)[:500]
                errors.append(record)
                results.append(record)
                continue
            changed += 1
        results.append(record)

    return {
        "status": "error" if errors else "ok",
        "channel": channel,
        "mode": "apply" if apply_changes else "dry-run",
        "checked": len(results),
        "changed": changed,
        "pending": pending,
        "errors": errors,
        "videos": results,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Align the titles of uploaded videos with their pack.",
    )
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
        "--history",
        type=Path,
        default=Path("shorts_engine/upload_history.json"),
        help="Upload history to read the pack mapping from.",
    )
    parser.add_argument(
        "--apply",
        action="store_true",
        help="Write the new titles. Without it, nothing is changed.",
    )
    parser.add_argument(
        "--report",
        type=Path,
        default=Path("shorts_engine/title_report.json"),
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
    try:
        raw = parse_token_text(cfg.token_path.read_text(encoding="utf-8-sig"))
        token_scopes = list(raw.get("scopes") or [])
        token_fingerprint = token_fingerprint_of(raw)
    except (OSError, ValueError) as exc:
        logger.error("Could not read the token: %s", exc)
        return 1

    missing = [scope for scope in MANAGE_SCOPES if scope not in token_scopes]
    if missing:
        logger.error("The token is missing %s", ", ".join(missing))
        return 1

    service = build_youtube_service(cfg, scopes=MANAGE_SCOPES)
    report = fix_titles(service, args.channel, args.history, apply_changes=args.apply)
    report["token_scopes"] = token_scopes
    report["token_fingerprint"] = token_fingerprint

    args.report.parent.mkdir(parents=True, exist_ok=True)
    args.report.write_text(
        json.dumps(report, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    logger.info(
        "Checked %s videos, %s changed.",
        report["checked"],
        report["changed"],
    )
    if report.get("errors"):
        logger.error("%s videos could not be updated.", len(report["errors"]))
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
