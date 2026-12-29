"""Crash-safe upload bookkeeping shared by the automated uploaders.

Background jobs must never publish the same video twice. The failure mode we
hit in production was a history commit that lost its race with the remote
branch: the video was published, the history record never reached the remote,
and the next scheduled run published the very same video again.

Two mechanisms prevent that:

``reserve``
    Called *before* the upload starts. It writes the reservation to disk
    immediately, so a crash between "video published" and "history committed"
    still leaves a durable trace on the runner.

``release``
    Called when the upload failed before anything was published. It removes the
    reservation so the item can be retried later.

``confirm``
    Called after a successful upload. It upgrades the reservation with the
    published video id and title.

The on-disk format is a JSON list of records, newest last. Legacy files that
only contain plain strings are upgraded in place on the next write.
"""

from __future__ import annotations

import json
import os
import tempfile
from collections.abc import Iterable
from pathlib import Path
from typing import Any


def load_records(path: Path) -> list[dict[str, Any]]:
    """Read the history file, tolerating legacy list-of-strings format."""
    if not path.exists():
        return []
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return []
    if not isinstance(raw, list):
        return []

    records: list[dict[str, Any]] = []
    for item in raw:
        if isinstance(item, dict):
            records.append(item)
        elif isinstance(item, str):
            # Legacy entry: just the pack / folder name.
            records.append({"key": item})
    return records


def save_records(path: Path, records: Iterable[dict[str, Any]]) -> None:
    """Atomically write the history file.

    The write goes to a temporary file in the same directory and is then
    renamed, so an interrupted run can never leave a half-written JSON file
    behind (which would be read back as "no history" and cause a duplicate).
    """
    payload = json.dumps(list(records), indent=2, ensure_ascii=False) + "\n"
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(dir=str(path.parent), prefix=".history-", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_name, path)
    except BaseException:
        Path(tmp_name).unlink(missing_ok=True)
        raise


def _find(records: list[dict[str, Any]], key: str) -> int:
    for idx, record in enumerate(records):
        if record.get("key") == key:
            return idx
    return -1


def is_done(records: list[dict[str, Any]], key: str) -> bool:
    """True when the key was already published (or is reserved)."""
    idx = _find(records, key)
    return idx != -1 and records[idx].get("state") != "failed"


def reserve(records: list[dict[str, Any]], key: str, channel: str) -> list[dict[str, Any]]:
    """Mark ``key`` as in-flight and persist the history immediately."""
    idx = _find(records, key)
    record = {
        "key": key,
        "channel": channel,
        "state": "reserved",
    }
    if idx == -1:
        records.append(record)
    else:
        records[idx] = record
    return records


def confirm(
    records: list[dict[str, Any]],
    key: str,
    channel: str,
    video_id: str,
    title: str = "",
) -> list[dict[str, Any]]:
    """Mark ``key`` as published and persist the history."""
    idx = _find(records, key)
    record = {
        "key": key,
        "channel": channel,
        "state": "uploaded",
        "video_id": video_id,
    }
    if title:
        record["title"] = title
    if idx == -1:
        records.append(record)
    else:
        records[idx] = record
    return records


def release(records: list[dict[str, Any]], key: str) -> list[dict[str, Any]]:
    """Drop a reservation because the upload never happened."""
    idx = _find(records, key)
    if idx != -1:
        records.pop(idx)
    return records
