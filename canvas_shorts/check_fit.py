"""Check that the words on a Veri Short fit on the screen.

The drawing shrinks a word when it is too wide, but it never shrinks it
below a floor. If a number is too long it ends up tiny, and a number
that cannot be read is worse than no number at all.

This measures the same strings the page measures, with the same floor,
so that a too-long number is caught before the video is made.

Usage:
    python -m canvas_shorts.check_fit data_shorts_emails
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

from PIL import ImageFont

ROOT = Path(__file__).resolve().parent

# The width and height the drawing uses.
CANVAS_W = 720

# The smallest the drawing is allowed to shrink a word to.
BIG_MIN_PX = 30
TAG_MIN_PX = 18
RESULT_MIN_PX = 20
CAPTION_MIN_PX = 24

FONT_BOLD = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"
FONT_REGULAR = "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"


def _font(path: str, size: int) -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(path, size)


def text_width(text: str, size: int, bold: bool = True) -> float:
    font = _font(FONT_BOLD if bold else FONT_REGULAR, size)
    return font.getlength(text)


def fitted_size(
    text: str,
    max_width: int,
    base_px: int,
    min_px: int,
    bold: bool = True,
) -> int:
    """The size the drawing would end up using, the same way it works."""
    size = base_px
    while size > min_px and text_width(text, size, bold) > max_width:
        size -= 2
    return size


def format_number(value: float, style: str) -> str:
    """The same way the page writes a number."""
    number = int(round(value))
    if style == "comma":
        return f"{number:,}"
    if style == "compact":
        if number >= 1_000_000_000_000:
            return "1 TRILLION"
        if number >= 1_000_000_000:
            return f"{number / 1_000_000_000:.1f}B"
        if number >= 1_000_000:
            return f"{number / 1_000_000:.1f}M"
        return f"{number:,}"
    return str(number)


def extract_literal(html: str) -> str | None:
    """The text of the data object inside the page."""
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
                return html[index : position + 1]
    return None


def extract_data(html: str) -> dict | None:
    """The data inside the page, whatever way the page writes it.

    Some of the pages write the data as JSON and some write it as a
    JavaScript object literal. Both are read the same way here, so that
    the check does not care which kind a page happens to use.
    """
    literal = extract_literal(html)
    if literal is None:
        return None
    try:
        return json.loads(literal)
    except json.JSONDecodeError:
        pass

    script = "let DATA = " + literal + "; process.stdout.write(JSON.stringify(DATA));"
    result = subprocess.run(
        ["node", "-e", script],
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode != 0:
        return None
    try:
        return json.loads(result.stdout)
    except json.JSONDecodeError:
        return None


def same_data(one: dict, two: dict) -> bool:
    """Whether two sets of data say the same thing.

    A key that is missing and a key that is set to an empty word mean
    the same thing on the screen, so they are not treated as different.
    """
    if set(one) != set(two):
        return False
    for key in one:
        first, second = one[key], two[key]
        if isinstance(first, list) and isinstance(second, list):
            if len(first) != len(second):
                return False
            for a, b in zip(first, second):
                if not same_data(a, b) if isinstance(a, dict) and isinstance(b, dict) else a != b:
                    return False
            continue
        if isinstance(first, dict) and isinstance(second, dict):
            if not same_data(first, second):
                return False
            continue
        if (first or "") != (second or ""):
            return False
    return True


def check_folder(name: str) -> list[str]:
    folder = ROOT / name
    data_path = folder / "data.json"
    index_path = folder / "index.html"
    if not data_path.exists():
        return [f"{name}: there is no data.json."]

    data = json.loads(data_path.read_text(encoding="utf-8"))
    problems: list[str] = []

    # Some pages draw their number a little larger than others.
    scenes = data.get("scenes", [])
    big_base = 112 if any("visual" in scene for scene in scenes) else 98

    for index, scene in enumerate(data.get("scenes", []), start=1):
        big = (
            str(scene.get("bigPrefix", ""))
            + format_number(scene["bigTo"], scene["bigFormat"])
            + str(scene.get("bigSuffix", ""))
        )
        size = fitted_size(big, CANVAS_W - 70, big_base, BIG_MIN_PX)
        if size <= BIG_MIN_PX:
            problems.append(
                f"{name} scene {index}: the number {big!r} is too wide even at "
                f"the smallest size ({size}px). Shorten it or use a smaller unit."
            )
        elif size < 42:
            problems.append(
                f"{name} scene {index}: the number {big!r} shrinks to {size}px, "
                "which is small to read."
            )

        tag = str(scene["tag"])
        tag_size = fitted_size(tag, CANVAS_W - 80, 34, TAG_MIN_PX)
        if tag_size <= TAG_MIN_PX:
            problems.append(f"{name} scene {index}: the label {tag!r} does not fit.")

        result = str(scene["result"])
        result_size = fitted_size(result, CANVAS_W - 80, 50, RESULT_MIN_PX)
        if result_size <= RESULT_MIN_PX:
            problems.append(f"{name} scene {index}: the line {result!r} does not fit.")

        caption = str(scene["caption"])
        words = caption.split(" ")
        for start in range(0, len(words), 4):
            line = " ".join(words[start : start + 4])
            line_size = fitted_size(line, CANVAS_W - 90, 60, CAPTION_MIN_PX, bold=False)
            if line_size <= CAPTION_MIN_PX:
                problems.append(
                    f"{name} scene {index}: the caption line {line!r} does not fit."
                )

    if index_path.exists():
        html = index_path.read_text(encoding="utf-8")
        embedded = extract_data(html)
        if embedded is None:
            problems.append(f"{name}: the page has no data in it.")
        elif not same_data(embedded, data):
            problems.append(
                f"{name}: the page and data.json do not say the same thing. "
                "Run: python -m canvas_shorts.make_data_short "
                f"{name} --sync"
            )
    else:
        problems.append(f"{name}: there is no index.html.")

    return problems


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if not args:
        args = sorted(p.name for p in ROOT.glob("data_shorts*") if p.is_dir())

    problems: list[str] = []
    for name in args:
        found = check_folder(name)
        for problem in found:
            print(problem)
        problems.extend(found)
        if not found:
            print(f"{name}: everything fits.")
    if problems:
        print(f"{len(problems)} problem(s).")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
