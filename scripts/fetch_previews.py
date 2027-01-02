"""Download the next-video previews of every channel.

The previews are built by the ``preview_next.yml`` workflow and are
attached to its run as an artifact. This finds the newest run of
every channel that has finished well and puts the video of that run
into ``previews/<channel>/<channel>.mp4``.

Usage::

    python scripts/fetch_previews.py
    python scripts/fetch_previews.py --channel canvas
    python scripts/fetch_previews.py --out-dir C:/videos/previews
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

CHANNELS = ("canvas", "chess", "en-data", "tr", "tr-story")
WORKFLOW = "preview_next.yml"
DEFAULT_OUT = Path("previews")


def run_gh(*args: str) -> tuple[int, str]:
    """Run gh and give back what it said."""
    result = subprocess.run(
        ["gh", *args], capture_output=True, text=True, encoding="utf-8"
    )
    return result.returncode, (result.stdout or "") + (result.stderr or "")


def run_artifacts(run_id: int) -> list[str]:
    """The names of the artifacts a run left behind."""
    code, out = run_gh(
        "api",
        f"repos/{{owner}}/{{repo}}/actions/runs/{run_id}/artifacts",
        "-q", ".artifacts[].name",
    )
    if code != 0:
        return []
    return [line.strip() for line in out.splitlines() if line.strip()]


def latest_runs() -> dict[str, int]:
    """The newest finished run of the workflow, for every channel.

    A run belongs to a channel, and the channel is written in the
    name of the artifact the run leaves behind. The name of the
    channel is not in the run itself, so the artifacts are asked for.
    """
    code, out = run_gh(
        "run", "list", "--workflow", WORKFLOW, "--limit", "30",
        "--json", "databaseId,conclusion",
    )
    if code != 0:
        print(out.strip())
        return {}
    try:
        runs = json.loads(out or "[]")
    except json.JSONDecodeError:
        return {}

    found: dict[str, int] = {}
    for entry in runs:
        if entry.get("conclusion") != "success":
            continue
        run_id = entry.get("databaseId")
        if not run_id:
            continue
        for name in run_artifacts(int(run_id)):
            if not name.startswith("preview-"):
                continue
            channel = name[len("preview-") :]
            if channel and channel not in found:
                found[channel] = int(run_id)
    return found


def download(run_id: int, channel: str, out_dir: Path) -> bool:
    """Put one preview into its own folder."""
    target = out_dir / channel
    target.mkdir(parents=True, exist_ok=True)
    code, out = run_gh(
        "run", "download", str(run_id),
        "--name", f"preview-{channel}",
        "--dir", str(target),
    )
    if code != 0:
        print(f"  {channel}: could not be downloaded\n{out.strip()}")
        return False
    video = target / f"{channel}.mp4"
    if video.exists():
        print(f"  {channel}: {video} ({video.stat().st_size} byte)")
        return True
    files = list(target.glob("*.mp4"))
    if files:
        print(f"  {channel}: {files[0]} ({files[0].stat().st_size} byte)")
        return True
    print(f"  {channel}: the artifact holds no video.")
    return False


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--channel",
        action="append",
        choices=CHANNELS,
        help="Only this channel (may be given more than once).",
    )
    parser.add_argument(
        "--out-dir",
        type=Path,
        default=DEFAULT_OUT,
        help="Where the videos are put. Default: previews",
    )
    args = parser.parse_args(argv)

    wanted = args.channel or list(CHANNELS)
    runs = latest_runs()
    if not runs:
        print("No finished preview run was found.")
        return 1

    missing = [channel for channel in wanted if channel not in runs]
    for channel in missing:
        print(f"  {channel}: no finished preview run was found.")

    print(f"The videos are put into {args.out_dir.resolve()}")
    ok = 0
    for channel in wanted:
        if channel not in runs:
            continue
        if download(runs[channel], channel, args.out_dir):
            ok += 1

    print(f"\n{ok} of {len(wanted)} preview(s) are ready.")
    return 0 if ok == len(wanted) else 1


if __name__ == "__main__":
    raise SystemExit(main())
