"""Report the health of every channel token.

A refresh token can die quietly: Google expires them after a while, and
re-authorising one channel can revoke the tokens of the others that share
the same account. The symptom only shows up in the upload pipeline, as a
stack trace, hours later.

This check answers three questions per channel, without touching a video:

``ok``
    The token refreshes and carries the scopes **this channel needs**. A
    channel that only uploads is healthy with an upload-only token; it
    never lists, hides or retitles a video, so the manage scope would be
    a burden it does not need.
``scope-limited``
    The token still works, but it was granted fewer scopes than the
    channel needs, so it can upload but cannot list, hide or retitle
    existing videos.
``revoked``
    The refresh token is dead. The channel needs a new authorisation.
``wrong-channel``
    The token belongs to a different channel than the one it is filed
    under. Uploads would land on the wrong channel.

Only the states that need a human decision end the run with an error.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from shorts_engine.services.youtube_client import (  # noqa: E402
    MANAGE_SCOPES,
    YOUTUBE_MANAGE_SCOPE,
    TokenRevokedError,
    TokenScopeError,
    build_youtube_service,
    channel_identity,
    list_own_videos,
    load_credentials,
)
from shorts_engine.channel_registry import (  # noqa: E402
    expected_channel,
    load_registry,
    required_scopes,
)
from shorts_engine.config import load_settings  # noqa: E402
from shorts_engine.token_utils import parse_token_text  # noqa: E402
from shorts_engine.token_utils import token_fingerprint as token_fingerprint_of  # noqa: E402

CHANNELS: dict[str, str] = {
    "en-data": "shorts_engine/token_uk.json",
    "tr": "shorts_engine/token.json",
    "tr-story": "shorts_engine/token_story.json",
    "canvas": "shorts_engine/token_canvas.json",
    "chess": "shorts_engine/token_chess.json",
}


def _token_sources() -> dict[str, dict[str, str]]:
    """Where the token of every channel came from.

    A channel whose secret is dead can still publish with the token of an
    earlier authorisation run. The report has to say that, otherwise a
    secret that needs to be written anew looks healthy.
    """
    path = Path("shorts_engine/channel_token_sources.json")
    if not path.exists():
        return {}
    try:
        loaded = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return loaded if isinstance(loaded, dict) else {}


def check_channel(name: str, token_path: Path) -> dict[str, Any]:
    """Check one channel's token and describe what it can do."""
    record: dict[str, Any] = {
        "channel": name,
        "token_path": str(token_path),
        "status": "unknown",
        "scopes": [],
        "fingerprint": "-",
        "detail": "",
    }
    source = _token_sources().get(name)
    if isinstance(source, dict):
        record["token_source"] = source.get("source", "unknown")
        if source.get("detail"):
            record["token_source_detail"] = source["detail"]
    if not token_path.is_file():
        record["status"] = "missing"
        record["detail"] = f"No token file at {token_path}."
        return record

    try:
        raw = parse_token_text(token_path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError) as exc:
        record["status"] = "broken"
        record["detail"] = f"The token file is not valid JSON: {exc}"
        return record

    record["scopes"] = list(raw.get("scopes") or [])
    record["fingerprint"] = token_fingerprint_of(raw)
    needed = required_scopes(name)
    record["required_scopes"] = list(needed)

    try:
        if YOUTUBE_MANAGE_SCOPE not in needed:
            # This channel only uploads. An upload-only token cannot list
            # videos or read its own channel identity, because both need a
            # read scope, so the live refresh is the proof that the token
            # still works.
            load_credentials(token_path, scopes=needed, force_refresh=True)
            record["status"] = "ok"
            record["detail"] = (
                "The token refreshes and carries the scopes this channel "
                "needs (upload only). It cannot list, hide or retitle "
                "videos, and its channel identity cannot be verified."
            )
            return record

        cfg = load_settings()
        from dataclasses import replace

        cfg = replace(cfg, token_path=token_path)
        service = build_youtube_service(cfg, scopes=MANAGE_SCOPES)
        # A real API call: building the service proves nothing, only a
        # request with the manage scope shows whether the token carries it.
        list_own_videos(service, max_results=1)
        # Which channel is the token bound to? A token that belongs to a
        # sibling channel publishes to the wrong channel, silently.
        identity = channel_identity(service)
        record["actual_channel"] = identity.get("handle", "unknown")
        expected = expected_channel(name)
        if expected and identity.get("handle", "").lower() != expected.lower():
            record["status"] = "wrong-channel"
            record["detail"] = (
                f"The token belongs to @{identity.get('handle')} but this "
                f"channel is @{expected}. Authorise again and pick @{expected} "
                "in the channel picker."
            )
            return record
    except TokenRevokedError as exc:
        record["status"] = "revoked"
        record["detail"] = str(exc)[:400]
        return record
    except TokenScopeError as exc:
        record["status"] = "scope-limited"
        record["detail"] = str(exc)[:400]
        return record
    except FileNotFoundError as exc:
        record["status"] = "missing"
        record["detail"] = str(exc)[:400]
        return record
    except Exception as exc:  # noqa: BLE001 - report, never crash the check
        message = str(exc)
        if "invalid_scope" in message:
            record["status"] = "scope-limited"
            record["detail"] = (
                "The token refreshes but was granted fewer scopes than "
                + ", ".join(MANAGE_SCOPES)
                + ". It can upload, but it cannot list, hide or retitle videos."
            )
        elif "invalid_grant" in message:
            record["status"] = "revoked"
            record["detail"] = f"The refresh token was rejected: {message}"[:400]
        elif "insufficient authentication scopes" in message or "403" in message:
            record["status"] = "scope-limited"
            record["detail"] = (
                "The API refused the request: the token does not carry the "
                "manage scope. It can upload, but it cannot list, hide or "
                "retitle videos."
            )
        else:
            record["status"] = "error"
            record["detail"] = message[:400]
        return record

    record["status"] = "ok"
    record["detail"] = "The token refreshes and carries the manage scope."
    return record


def main() -> int:
    report = {
        "channels": [check_channel(name, Path(path)) for name, path in CHANNELS.items()],
    }
    Path("shorts_engine/health_report.json").parent.mkdir(parents=True, exist_ok=True)
    Path("shorts_engine/health_report.json").write_text(
        json.dumps(report, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    print(json.dumps(report, indent=2, ensure_ascii=False))

    broken = [c for c in report["channels"] if c["status"] != "ok"]
    if broken:
        print("")
        for channel in broken:
            print(f"!! {channel['channel']}: {channel['status']} - {channel['detail']}")
        return 1
    print("")
    print("Every channel token is healthy.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
