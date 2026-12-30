"""Helpers for working with the stored OAuth token files."""

from __future__ import annotations

import hashlib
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
