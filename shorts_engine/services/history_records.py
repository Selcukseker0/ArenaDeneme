"""The records of the upload history, from both sides.

Two runs of the same channel can start at the same time. Both read the
history, both see the same item as "not published yet", and both publish
it. The remote history holds what the other run has already reserved, so
it is read as well and the two lists are merged before an item is
picked.

The rules are simple:

* a record is recognised by its key (the pack or folder name), so the
  same record is never written twice,
* the local version wins on a clash, because it is the one the running
  job has just written,
* a record of the remote is never dropped, so a reservation made by
  another run keeps the item out of this run's queue.
"""

from __future__ import annotations

import json
import subprocess
from pathlib import Path
from typing import Any

BRANCH = "main"


def record_key(record: Any) -> tuple[Any, ...] | None:
    """How a record is recognised, so the same one is not written twice."""
    if not isinstance(record, dict):
        return None
    if "key" in record:
        return ("key", str(record["key"]))
    if "folder" in record:
        seed = record.get("seed")
        return ("folder", str(record["folder"]), str(seed))
    if "episode" in record:
        return ("episode", str(record["episode"]))
    if "video_id" in record:
        return ("video", str(record["video_id"]))
    if "channel" in record:
        return ("channel", str(record["channel"]))
    return None


def merge_records(mine: Any, theirs: Any) -> Any:
    """Combine two history files without losing a record.

    The list of the remote comes first and the local list follows. A
    record that exists in both is written once, with the local version,
    because that is the one the running job has just written.
    """
    if not isinstance(mine, list) or not isinstance(theirs, list):
        # A file that is not a list (an error report, for instance) has
        # no records to merge; the local one is the newer word.
        return mine if mine is not None else theirs

    merged: list[Any] = []
    seen: set[tuple[Any, ...]] = set()
    for record in theirs:
        key = record_key(record)
        if key is not None:
            if key in seen:
                continue
            seen.add(key)
        merged.append(record)
    for record in mine:
        key = record_key(record)
        if key is not None:
            if key in seen:
                # The local version is the newer one.
                merged = [r for r in merged if record_key(r) != key]
                seen.discard(key)
            seen.add(key)
        merged.append(record)
    return merged


def parse_records(raw: str) -> list[dict[str, Any]]:
    """Read a history file, tolerating the formats it has had.

    The file is either a list of records or a mapping of channel name to
    the records of that channel. A list of plain strings is the oldest
    format and is upgraded on the fly.
    """
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        return []
    records: list[dict[str, Any]] = []
    if isinstance(data, list):
        for item in data:
            if isinstance(item, dict):
                records.append(item)
            elif isinstance(item, str):
                records.append({"key": item})
        return records
    if isinstance(data, dict):
        for channel, items in data.items():
            if not isinstance(items, list):
                continue
            for item in items:
                if isinstance(item, dict):
                    record = dict(item)
                    record.setdefault("channel", channel)
                    records.append(record)
                elif isinstance(item, str):
                    records.append({"key": item, "channel": channel})
    return records


def load_remote_records(
    path: str | Path, branch: str = BRANCH, cwd: str | Path | None = None
) -> list[dict[str, Any]]:
    """The records that the branch carries.

    A run that starts while another one is still working reads them, so
    the item the other run reserved is not picked again. A branch that
    cannot be read leaves the local list alone: the upload then goes on
    as it did before.
    """
    where = str(cwd) if cwd else None
    # The branch has to be brought up to date first: what the other run
    # reserved is only there after its push.
    try:
        subprocess.run(
            ["git", "fetch", "origin", branch],
            capture_output=True,
            text=True,
            timeout=120,
            cwd=where,
        )
    except (OSError, subprocess.SubprocessError):
        pass
    try:
        result = subprocess.run(
            ["git", "show", f"origin/{branch}:{path}"],
            capture_output=True,
            text=True,
            timeout=60,
            cwd=where,
        )
    except (OSError, subprocess.SubprocessError):
        return []
    if result.returncode != 0:
        return []
    return parse_records(result.stdout)


def merge_with_remote(
    records: list[dict[str, Any]],
    path: str | Path,
    branch: str = BRANCH,
    cwd: str | Path | None = None,
) -> list[dict[str, Any]]:
    """Add the records of the branch to the local ones."""
    remote = load_remote_records(path, branch, cwd)
    if not remote:
        return records
    merged = merge_records(records, remote)
    return merged if isinstance(merged, list) else records


def merge_grouped_with_remote(
    history: dict[str, list[dict[str, Any]]],
    path: str | Path,
    branch: str = BRANCH,
    cwd: str | Path | None = None,
) -> dict[str, list[dict[str, Any]]]:
    """Add the records of the branch to a history that is grouped by channel."""
    remote = load_remote_records(path, branch, cwd)
    if not remote:
        return history
    grouped: dict[str, list[dict[str, Any]]] = {}
    for record in remote:
        channel = str(record.get("channel") or "")
        if not channel:
            continue
        grouped.setdefault(channel, []).append(record)
    merged = dict(history)
    for channel, records in grouped.items():
        current = merged.get(channel, [])
        combined = merge_records(current, records)
        if isinstance(combined, list):
            merged[channel] = combined
    return merged
