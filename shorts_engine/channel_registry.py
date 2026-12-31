"""Which YouTube channel each of the project's channels is.

The OAuth consent screen lets the account pick a channel, and the token is
bound to that pick. Two of the channels carry the same display name
("Selçuk Şeker"), so only the handle tells them apart. A token bound to
the wrong channel publishes to the wrong channel and says nothing about
it, so the binding is checked rather than assumed.
"""

from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path

from shorts_engine.services.youtube_client import MANAGE_SCOPES, YOUTUBE_UPLOAD_SCOPE

REGISTRY_PATH = Path(__file__).resolve().parent / "channels.json"

# The short names used in ``channels.json`` and the OAuth scopes they mean.
SCOPE_NAMES = {
    "upload": YOUTUBE_UPLOAD_SCOPE,
    "manage": "https://www.googleapis.com/auth/youtube.force-ssl",
}


@lru_cache(maxsize=1)
def load_registry() -> dict[str, dict[str, str]]:
    """The channel registry, keyed by the project's channel names."""
    raw = json.loads(REGISTRY_PATH.read_text(encoding="utf-8"))
    return {
        name: value
        for name, value in raw.items()
        if not name.startswith("_") and isinstance(value, dict)
    }


def expected_channel(channel: str) -> str:
    """The YouTube handle the given project channel is expected to be."""
    entry = load_registry().get(channel, {})
    return str(entry.get("handle") or "")


def channel_title(channel: str) -> str:
    """The channel's display name."""
    entry = load_registry().get(channel, {})
    return str(entry.get("title") or "")


def required_scopes(channel: str) -> tuple[str, ...]:
    """The OAuth scopes the given channel actually needs.

    A channel that only ever uploads does not need the manage scope: it
    never lists, hides or retitles a video. Asking for more than the
    channel needs turns a working token into a broken one, because the
    consent screen has to grant every scope that is asked for.
    """
    entry = load_registry().get(channel, {})
    names = entry.get("scopes") or ["upload", "manage"]
    scopes = tuple(SCOPE_NAMES[name] for name in names if name in SCOPE_NAMES)
    return scopes or MANAGE_SCOPES
