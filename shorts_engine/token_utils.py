"""Helpers for working with the stored OAuth token files."""

from __future__ import annotations

import hashlib
import json
from typing import Any


def token_fingerprint(token: dict[str, Any]) -> str:
    """Short, non-reversible fingerprint of a token's refresh token.

    Two token files can be compared without exposing either of them: the
    fingerprint is the same only for the very same refresh token. That makes
    it possible to tell "the secret still holds the old token" from "the
    secret holds the renewed one" without showing the credential itself.
    """
    refresh = str(token.get("refresh_token") or "")
    if not refresh:
        return "-"
    return hashlib.sha256(refresh.encode("utf-8")).hexdigest()[:16]


def parse_token_text(text: str) -> dict[str, Any]:
    """Parse a stored token, tolerating the ways a secret can get mangled.

    A token travels through several shells before it reaches the secret
    store, and each of them can wrap the JSON in quotes, prepend a byte-order
    mark or escape the inner quotes. The strict parse is always tried first;
    the lenient ones only run when the strict one fails.
    """
    base = text.lstrip("﻿").strip()
    candidates = [base]
    if len(base) >= 2 and base.startswith('"') and base.endswith('"'):
        candidates.append(base[1:-1].strip())
    candidates.append(base.replace('\\"', '"'))
    candidates.append(base.replace('\\"', '"').strip().strip('"').strip())

    last_error: ValueError | None = None
    for candidate in candidates:
        try:
            data = json.loads(candidate)
        except ValueError as exc:
            last_error = exc
            continue
        if isinstance(data, dict):
            return data
    raise last_error if last_error is not None else ValueError("empty token")


def describe_token_text(text: str) -> dict[str, Any]:
    """Safe facts about a token value — never the credential itself.

    Used to tell "the secret was truncated" from "the shell mangled the
    quotes" without printing any part of the secret.
    """
    stripped = text.strip()
    return {
        "length": len(text),
        "line_count": text.count("\n") + 1,
        "starts_with_brace": stripped.startswith("{"),
        "ends_with_brace": stripped.endswith("}"),
        "starts_with_quote": stripped.startswith('"'),
        "has_bom": text.startswith("﻿"),
        "quote_count": text.count('"'),
    }
