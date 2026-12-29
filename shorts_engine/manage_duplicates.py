"""Find and neutralise duplicate uploads on a YouTube channel.

A background job that publishes the same video twice is not just a cosmetic
problem: YouTube treats near-identical uploads as reused content and stops
recommending any of them. This tool lists the channel's own uploads, groups
them by title, and reports the duplicates.

By default duplicates are made ``private`` (reversible). Pass ``--delete`` to
remove them permanently.

Requires the ``youtube.force-ssl`` scope. The daily upload workflow only uses
``youtube.upload``, so run this with a token that carries the manage scope::

    python -m shorts_engine.manage_duplicates --token-path shorts_engine/token_uk.json
"""

from __future__ import annotations

import argparse
import json
import logging
import re
from collections import defaultdict
from pathlib import Path
from typing import Any

from shorts_engine.config import load_settings
from shorts_engine.services.youtube_client import (
    MANAGE_SCOPES,
    build_youtube_service,
    delete_video,
    list_own_videos,
    set_video_privacy,
)

logger = logging.getLogger(__name__)


# Series marker inside a title, e.g. "FOOTY #4" or "FİLM #15".
_SERIES_RE = re.compile(r"([A-Za-zÇĞİÖŞÜçğıöşü][A-Za-zÇĞİÖŞÜçğıöşü ]{0,24}?#\d+)")


def series_key(title: str) -> str:
    """Extract the series marker from a title, if there is one.

    The same pack was published twice with different titles when the title
    format changed ("FOOTY #4 | Guess 3 Players!" became
    "Comment your score out of 3! (FOOTY #4)"). Grouping by title alone
    misses that pair, so the series marker is used as a second identity.
    """
    match = _SERIES_RE.search(title or "")
    return match.group(1).strip().upper() if match else ""


def group_by_title(videos: list[dict[str, Any]]) -> dict[str, list[dict[str, Any]]]:
    """Group videos that are the same upload.

    Two identities are used: the exact title (same pack, same title format)
    and the series marker (same pack, different title format).
    """
    by_title: dict[str, list[dict[str, Any]]] = defaultdict(list)
    by_series: dict[str, list[dict[str, Any]]] = defaultdict(list)

    for video in videos:
        title = (video.get("snippet", {}).get("title") or "").strip()
        if not title:
            continue
        by_title[title.lower()].append(video)
        key = series_key(title)
        if key:
            by_series[key].append(video)

    groups: dict[str, list[dict[str, Any]]] = {}
    for key, items in by_title.items():
        if len(items) > 1:
            groups[f"title:{key}"] = items
    for key, items in by_series.items():
        if len(items) > 1:
            merged = {id(item): item for item in groups.get(f"series:{key}", [])}
            for item in items:
                merged[id(item)] = item
            groups[f"series:{key}"] = list(merged.values())
    return groups


def view_count(video: dict[str, Any]) -> int:
    """Number of views, or 0 when the statistics are missing."""
    raw = video.get("statistics", {}).get("viewCount")
    try:
        return int(raw)
    except (TypeError, ValueError):
        return 0


def choose_survivor(items: list[dict[str, Any]]) -> dict[str, Any]:
    """Pick the copy that must stay public.

    The one with the most views is kept: it already carries the channel's
    engagement and is the strongest candidate for the algorithm. Ties are
    broken by the earliest publish date.
    """
    return min(
        items,
        key=lambda v: (-view_count(v), v.get("snippet", {}).get("publishedAt") or ""),
    )


HISTORY_FILES = (
    Path("shorts_engine/upload_history.json"),
    Path("shorts_engine/chat_upload_history.json"),
    Path("shorts_engine/data_upload_history.json"),
    Path("shorts_engine/canvas_upload_history.json"),
)


def repoint_history(hidden_to_kept: dict[str, str]) -> list[str]:
    """Point history entries at the surviving copy of a hidden video.

    The pipeline's bookkeeping must not reference a video that is no longer
    public, otherwise the channel record and the history disagree.
    """
    updated: list[str] = []
    for path in HISTORY_FILES:
        if not path.is_file():
            continue
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue

        changed = False

        def _rewrite(obj: Any) -> None:
            nonlocal changed
            if isinstance(obj, dict):
                video_id = obj.get("video_id")
                if video_id in hidden_to_kept:
                    obj["video_id"] = hidden_to_kept[video_id]
                    obj["replaced_by"] = hidden_to_kept[video_id]
                    changed = True
                for value in obj.values():
                    _rewrite(value)
            elif isinstance(obj, list):
                for value in obj:
                    _rewrite(value)

        _rewrite(raw)
        if changed:
            path.write_text(json.dumps(raw, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
            updated.append(path.as_posix())
    return updated


def report(groups: dict[str, list[dict[str, Any]]]):
    """Print the duplicate groups and return them."""
    for title, items in groups.items():
        logger.warning("DUPLICATE: %r (%d copies)", title, len(items))
        survivor = choose_survivor(items)
        for item in items:
            snippet = item.get("snippet", {})
            status = item.get("status", {})
            mark = "KEEP" if item.get("id") == survivor.get("id") else "HIDE"
            logger.warning(
                "    [%s] %s  published=%s  privacy=%s  views=%s  %s",
                mark,
                item.get("id"),
                snippet.get("publishedAt"),
                status.get("privacyStatus"),
                view_count(item),
                snippet.get("title"),
            )
    return list(groups.items())


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--token-path", type=Path, default=None, help="Override YOUTUBE_TOKEN_PATH.")
    parser.add_argument("--delete", action="store_true", help="Delete duplicates instead of privatising them.")
    parser.add_argument("--dry-run", action="store_true", help="Only report, do not change anything.")
    parser.add_argument(
        "--report",
        type=Path,
        default=Path("shorts_engine/duplicate_report.json"),
        help="Where to write the machine-readable outcome.",
    )
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s | %(levelname)-7s | %(message)s")

    def _write_report(payload: dict[str, Any]) -> None:
        """Persist the outcome so it survives a failed run."""
        try:
            args.report.parent.mkdir(parents=True, exist_ok=True)
            args.report.write_text(
                json.dumps(payload, indent=2, ensure_ascii=False) + "\n",
                encoding="utf-8",
            )
        except OSError as exc:
            logger.warning("Could not write report: %s", exc)

    cfg = load_settings()
    if args.token_path is not None:
        from dataclasses import replace

        cfg = replace(cfg, token_path=args.token_path)

    # Record what the token actually carries. A token that was refreshed with
    # a wider scope still serves a cached access token minted for the old,
    # narrower scope, which shows up as a 403 on the first API call.
    token_path = args.token_path or cfg.token_path
    token_scopes: list[str] = []
    token_error = ""
    try:
        raw_token = json.loads(token_path.read_text(encoding="utf-8"))
        token_scopes = list(raw_token.get("scopes") or [])
    except FileNotFoundError:
        token_error = f"No token file at {token_path}. The channel secret is missing or empty."
    except ValueError:
        token_error = (
            f"The token file {token_path} is not valid JSON. The channel secret is "
            "probably empty or truncated."
        )
    except OSError as exc:
        token_error = f"The token file {token_path} could not be read: {exc}"

    if token_error:
        logger.error("%s", token_error)
        _write_report(
            {
                "status": "error",
                "stage": "token",
                "error": token_error[:2000],
                "token_scopes": token_scopes,
                "requested_scopes": list(MANAGE_SCOPES),
                "hint": (
                    "Check that the repository secret for this channel holds a valid "
                    "token JSON."
                ),
            }
        )
        return 1

    try:
        service = build_youtube_service(cfg, scopes=MANAGE_SCOPES)
        videos = list_own_videos(service)
    except Exception as exc:  # noqa: BLE001
        message = str(exc)
        scope_problem = "invalid_scope" in message or "insufficient authentication scopes" in message
        if scope_problem:
            logger.error(
                "The stored token was never granted the youtube.force-ssl scope, "
                "and a refresh token can only be upgraded to scopes the user "
                "already consented to. Re-authorise once with "
                "`python -m shorts_engine.auth_setup` (a browser confirmation is "
                "required) and update the token secret."
            )
        else:
            logger.error(
                "Could not list the channel's videos (%s). This tool needs the "
                "youtube.force-ssl scope; the daily upload token only has youtube.upload.",
                exc,
            )
        _write_report(
            {
                "status": "error",
                "stage": "list",
                "error": message[:2000],
                "token_scopes": token_scopes,
                "requested_scopes": list(MANAGE_SCOPES),
                "hint": (
                    "Re-authorise with `python -m shorts_engine.auth_setup` to grant "
                    "the youtube.force-ssl scope, then update the token secret."
                    if scope_problem
                    else ""
                ),
            }
        )
        return 1

    groups = group_by_title(videos)
    if not groups:
        logger.info("No duplicate titles found across %d uploads.", len(videos))
        _write_report(
            {
                "status": "clean",
                "uploads": len(videos),
                "duplicates": [],
                "token_scopes": token_scopes,
            }
        )
        return 0

    report(groups)

    if args.dry_run:
        logger.info("Dry run: nothing was changed.")
        _write_report(
            {
                "status": "dry-run",
                "uploads": len(videos),
                "token_scopes": token_scopes,
                "duplicates": {
                    title: [item.get("id") for item in items] for title, items in groups.items()
                },
            }
        )
        return 0

    kept: dict[str, str] = {}
    changed: list[str] = []
    hidden_to_kept: dict[str, str] = {}
    for title, items in groups.items():
        keep = choose_survivor(items)
        survivor_id = str(keep.get("id"))
        kept[title] = survivor_id
        for item in items:
            if item.get("id") == keep.get("id"):
                continue
            video_id = str(item.get("id"))
            try:
                if args.delete:
                    delete_video(video_id, service)
                else:
                    set_video_privacy(video_id, "private", service)
                changed.append(video_id)
                hidden_to_kept[video_id] = survivor_id
            except Exception as exc:  # noqa: BLE001
                logger.warning("Could not neutralise %s: %s", video_id, exc)

    touched = repoint_history(hidden_to_kept)
    if touched:
        logger.info("History files updated: %s", ", ".join(touched))

    logger.info("Done. %d duplicate copies were neutralised.", len(changed))
    _write_report(
        {
            "status": "ok",
            "uploads": len(videos),
            "token_scopes": token_scopes,
            "action": "delete" if args.delete else "private",
            "kept": kept,
            "changed": changed,
            "history_updated": touched,
        }
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
