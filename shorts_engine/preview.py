"""Stop a channel before it publishes, and say what was rendered.

The creator wants to see the next video of every channel before it
goes up. Rendering and publishing are the same work up to the last
moment, so the uploader is told to stop after the render: it writes
the file, and the file is handed over as an artifact to look at.

The uploader says which file it wrote on one line, so the workflow
does not have to guess where the video is.
"""

from __future__ import annotations

from pathlib import Path

MARKER = "PREVIEW="


def preview_ready(video_path: Path | str, note: str = "") -> int:
    """Say that the file is ready to be watched, and stop here.

    Nothing is uploaded. The video is only on the channel when the
    creator says so.
    """
    path = Path(video_path)
    if not path.exists():
        print(f"::error::The preview was not written: {path} does not exist.")
        return 1
    print(f"{MARKER}{path.resolve()}")
    if note:
        print(note)
    print(f"The preview of {path.name} is ready. Nothing was published.")
    return 0
