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

REGISTRY_PATH = Path(__file__).resolve().parent / "channels.json"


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
