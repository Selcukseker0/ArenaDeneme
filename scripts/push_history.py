"""Push the upload history without losing a record.

Two runs of the same channel can finish at the same time. Both add a
record to the same JSON list, both try to push, and the second one
finds the branch already moved. The push then fails, the run gives up
or the record is dropped in the retry — and the video it published is
uploaded again on the next run.

This merges the records instead. The records of ``main`` are read
first and the local ones are added on top, so a record that is in
either list stays, and a record that is in both is written once with
the local version, because that is the one the running job has just
written.

The order matters:

1. the local change is committed on top of the current branch,
2. ``main`` is merged in, and a history file that both sides changed
   is not taken from either side but merged record by record,
3. the result is pushed. Because the merge commit has ``main`` as one
   of its parents, the push is a fast-forward and is never rejected.

Usage:
    python scripts/push_history.py --message "Update history [skip ci]" \\
        --file shorts_engine/canvas_upload_history.json
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

# The script is started from the repository root, so the package that
# holds the record rules is reachable.
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from shorts_engine.services.history_records import merge_records, record_key  # noqa: E402

BRANCH = "main"
PUSH_ATTEMPTS = 5

# Git opens an editor when a merge commit is written.
GIT_ENV = {**os.environ, "GIT_EDITOR": "true", "GIT_MERGE_AUTOEDIT": "no"}


def run(*args: str, check: bool = True) -> subprocess.CompletedProcess[str]:
    result = subprocess.run(args, capture_output=True, text=True, env=GIT_ENV)
    if check and result.returncode != 0:
        sys.stderr.write(result.stdout + result.stderr)
        raise SystemExit(f"command failed: {' '.join(args)}")
    return result


def normalise_text(text: str | None) -> str | None:
    """Drop the records that are written twice in the same file."""
    if text is None:
        return None
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        return text
    if not isinstance(data, list):
        return text
    cleaned = merge_records(data, [])
    if cleaned == data:
        return text
    return json.dumps(cleaned, indent=2, ensure_ascii=False) + "\n"


def read_text(path: str) -> str | None:
    try:
        return Path(path).read_text(encoding="utf-8")
    except OSError:
        return None


def merge_text(mine: str | None, theirs: str | None) -> str | None:
    """Merge the text of a file, record by record when it holds records."""
    if mine is None:
        return theirs
    if theirs is None:
        return mine
    try:
        my_data = json.loads(mine)
        their_data = json.loads(theirs)
    except json.JSONDecodeError:
        return mine
    if not isinstance(my_data, list) or not isinstance(their_data, list):
        return mine
    merged = merge_records(my_data, their_data)
    return json.dumps(merged, indent=2, ensure_ascii=False) + "\n"


def read_from_main(path: str, branch: str = BRANCH) -> str | None:
    result = run("git", "show", f"origin/{branch}:{path}", check=False)
    if result.returncode != 0:
        return None
    return result.stdout


def write_text(path: str, text: str) -> None:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(text, encoding="utf-8")


def stage(files: list[str]) -> None:
    """Put the files of this run into the index, deletions included."""
    for name in files:
        if Path(name).exists():
            run("git", "add", "--", name, check=False)
        else:
            run("git", "rm", "--cached", "--ignore-unmatch", "--", name, check=False)


def files_changed_by_main(branch: str) -> set[str]:
    """The files that ``main`` changed since the two sides split."""
    base = run(
        "git", "merge-base", "HEAD", f"origin/{branch}", check=False
    ).stdout.strip()
    if not base:
        return set()
    diff = run("git", "diff", "--name-only", base, f"origin/{branch}", check=False)
    return {line.strip() for line in diff.stdout.splitlines() if line.strip()}


def merge_records_of_main(
    files: list[str], local: dict[str, str | None], branch: str
) -> None:
    """Write the history files with the records of both sides.

    A history file that ``main`` changed is not taken from either side
    but merged record by record, also when git did not mark it as
    clashing: a record that ``main`` added while this run was working
    must not be dropped.
    """
    changed = files_changed_by_main(branch)
    for name in files:
        if name not in changed:
            continue
        theirs = read_from_main(name, branch)
        if theirs is None:
            continue
        merged = merge_text(local.get(name), theirs)
        if merged is not None and read_text(name) != merged:
            write_text(name, merged)
            stage([name])


def settle_conflicts(files: list[str]) -> None:
    """Finish a merge that both sides changed.

    A file that clashes and is not a history file is taken from this
    run, because this run is the newer word about it.
    """
    unmerged = run("git", "diff", "--name-only", "--diff-filter=U", check=False)
    for name in (line.strip() for line in unmerged.stdout.splitlines()):
        if not name or name in files:
            continue
        run("git", "checkout", "--ours", "--", name, check=False)
        run("git", "add", "--", name, check=False)


def merge_in_progress() -> bool:
    return Path(".git/MERGE_HEAD").exists()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--message", required=True, help="commit message")
    parser.add_argument(
        "--file",
        action="append",
        default=[],
        dest="files",
        help="history file to merge and commit; may be given more than once",
    )
    parser.add_argument("--branch", default=BRANCH)
    args = parser.parse_args()

    run("git", "config", "user.name", "github-actions[bot]")
    run(
        "git",
        "config",
        "user.email",
        "41898282+github-actions[bot]@users.noreply.com",
    )

    # The records of this run, kept aside so that a retry cannot lose
    # them and a merge cannot overwrite them.
    local = {}
    for name in args.files:
        text = read_text(name)
        cleaned = normalise_text(text)
        if cleaned is not None and cleaned != text:
            write_text(name, cleaned)
        local[name] = cleaned

    stage(args.files)
    if run("git", "diff", "--cached", "--quiet", check=False).returncode != 0:
        run("git", "commit", "-m", args.message)

    for attempt in range(1, PUSH_ATTEMPTS + 1):
        run("git", "fetch", "origin", args.branch, check=False)
        merge = run("git", "merge", "--no-edit", f"origin/{args.branch}", check=False)
        if merge.returncode != 0:
            settle_conflicts(args.files)
            merge_records_of_main(args.files, local, args.branch)
            if merge_in_progress():
                run("git", "commit", "--no-edit", check=False)
        else:
            merge_records_of_main(args.files, local, args.branch)

        if run("git", "diff", "--cached", "--quiet", check=False).returncode != 0:
            run("git", "commit", "-m", args.message)

        push = run("git", "push", "origin", f"HEAD:{args.branch}", check=False)
        if push.returncode == 0:
            print(f"History pushed (attempt {attempt}).")
            return 0

        sys.stderr.write(push.stdout + push.stderr)
        print(f"Push attempt {attempt} failed; retrying...")
        run("git", "merge", "--abort", check=False)

    sys.stderr.write(
        f"Could not push the history after {PUSH_ATTEMPTS} attempts.\n"
    )
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
