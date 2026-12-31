"""Make a Veri Short folder from a small description.

A Veri Short is a canvas animation with a number that counts up. The
drawing is the same every time, so the only thing a new video needs is
its data: the scenes, the numbers, and the sentence that is said over
them.

This tool takes that data and writes the folder, so that a new video
cannot be built by hand and get its text out of step with its drawing.

Usage:
    python -m canvas_shorts.make_data_short data_shorts_lightyear --from spec.json
    python -m canvas_shorts.make_data_short data_shorts_lightyear --from spec.json --check
    python -m canvas_shorts.make_data_short data_shorts_sun --sync
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent

# The template every Veri Short is drawn with. The data is written into
# it; the drawing stays the same.
TEMPLATE = ROOT / "data_shorts_sun" / "index.html"

REQUIRED_SCENE_KEYS = {
    "start",
    "end",
    "tag",
    "bigFrom",
    "bigTo",
    "bigFormat",
    "result",
    "tone",
    "caption",
}

# The word before the number is not always there. A page that has no
# suffix simply writes the number on its own.
OPTIONAL_SCENE_KEYS = {"bigSuffix", "bigPrefix"}


def check_spec(spec: dict[str, Any]) -> list[str]:
    """What is wrong with a description."""
    problems: list[str] = []

    scenes = spec.get("scenes")
    if not isinstance(scenes, list) or not scenes:
        return ["The description has no scenes."]

    previous_end = 0.0
    for index, scene in enumerate(scenes, start=1):
        where = f"scene {index}"
        missing = REQUIRED_SCENE_KEYS - set(scene)
        if missing:
            problems.append(f"{where} is missing: {', '.join(sorted(missing))}.")
        start = float(scene.get("start", previous_end))
        end = float(scene.get("end", start))
        if end <= start:
            problems.append(f"{where} ends before it starts.")
        if abs(start - previous_end) > 0.001:
            problems.append(
                f"{where} starts at {start}s but the scene before it ended at {previous_end}s."
            )
        previous_end = end
        if missing:
            continue
        if scene["tone"] not in {"normal", "shock"}:
            problems.append(f"{where} has an unknown tone {scene['tone']!r}.")
        if scene["bigFormat"] not in {"int", "comma", "compact"}:
            problems.append(f"{where} has an unknown number format {scene['bigFormat']!r}.")
        caption = str(scene["caption"]).strip()
        if not caption:
            problems.append(f"{where} has no caption; there would be nothing to say.")
        elif caption.endswith((",", ";", ":")):
            # The voiceover adds the full stop. A caption that stops on a
            # comma is an unfinished sentence.
            problems.append(f"{where} caption ends on a comma: {caption!r}.")

    duration = float(spec.get("duration") or 0.0)
    if duration <= 0:
        problems.append("The video has no duration.")
    elif abs(previous_end - duration) > 0.001:
        problems.append(
            f"The scenes end at {previous_end}s but the video is {duration}s long."
        )
    return problems


def build_index(template: str, spec: dict[str, Any], title: str) -> str:
    """The drawing with the new data written into it."""
    payload = json.dumps(spec, ensure_ascii=False)
    template = re.sub(
        r"const DATA = \{.*?\};",
        f"const DATA = {payload};",
        template,
        count=1,
        flags=re.S,
    )
    template = re.sub(
        r"<title>.*?</title>",
        f"<title>{title}</title>",
        template,
        count=1,
    )
    return template


def replace_data(html: str, payload: str) -> str | None:
    """Put new data into a page, wherever the old data was.

    The old data is found by counting braces, because some pages write
    it as one long line and some write it across many lines.
    """
    marker = "const DATA ="
    start = html.find(marker)
    if start < 0:
        return None
    index = html.find("{", start)
    if index < 0:
        return None
    depth = 0
    in_string = False
    escape = False
    quote = ""
    for position in range(index, len(html)):
        character = html[position]
        if in_string:
            if escape:
                escape = False
            elif character == "\\":
                escape = True
            elif character == quote:
                in_string = False
            continue
        if character in "\"'":
            in_string = True
            quote = character
        elif character == "{":
            depth += 1
        elif character == "}":
            depth -= 1
            if depth == 0:
                return html[:index] + payload + html[position + 1 :]
    return None


def sync_folder(name: str) -> int:
    """Write the data of a folder into its own drawing.

    The drawing carries its data in two places: in ``data.json``, which
    the voice and the title are made from, and inside the page, which is
    what the browser actually draws. When one is changed and the other
    is not, the number on the screen and the number that is said do not
    match. This puts the same data in both places.
    """
    folder = ROOT / name
    data_path = folder / "data.json"
    index_path = folder / "index.html"
    if not data_path.exists() or not index_path.exists():
        print(f"{name}: there is no data.json and index.html to bring together.")
        return 1

    spec = json.loads(data_path.read_text(encoding="utf-8"))
    problems = check_spec(spec)
    for problem in problems:
        print(f"{name}: {problem}")
    if problems:
        return 1

    html = index_path.read_text(encoding="utf-8")
    payload = json.dumps(spec, ensure_ascii=False)
    new_html = replace_data(html, payload)
    if new_html is None:
        print(f"{name}: there is no data in the page to update.")
        return 1
    if new_html != html:
        index_path.write_text(new_html, encoding="utf-8")
        print(f"{name}: the page now matches data.json.")
    else:
        print(f"{name}: the page already matches data.json.")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", help="The name of the folder to write.")
    parser.add_argument("--from", dest="spec_path", type=Path)
    parser.add_argument("--title", default="", help="The title of the drawing.")
    parser.add_argument("--check", action="store_true", help="Only report what is wrong.")
    parser.add_argument(
        "--sync",
        action="store_true",
        help="Write data.json into the page that is already there.",
    )
    args = parser.parse_args(argv)

    if args.sync:
        return sync_folder(args.folder)

    if not args.spec_path:
        parser.error("--from is needed unless --sync is given.")

    spec = json.loads(args.spec_path.read_text(encoding="utf-8"))
    problems = check_spec(spec)
    for problem in problems:
        print(f"{args.folder}: {problem}")
    if problems:
        return 1

    if args.check:
        print(f"{args.folder}: the description is sound.")
        return 0

    template = TEMPLATE.read_text(encoding="utf-8")
    title = args.title or str(spec.get("title") or args.folder)
    target = ROOT / args.folder
    target.mkdir(parents=True, exist_ok=True)
    (target / "data.json").write_text(
        json.dumps(spec, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    (target / "index.html").write_text(build_index(template, spec, title), encoding="utf-8")
    print(f"{args.folder}: written.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
