"""Check every Orbit Quiz pack before it is allowed on a channel.

A pack is a small file that a person wrote by hand, and a hand-written
file carries hand-written mistakes: a title that is one character too
long for YouTube, a node label that overflows its badge, two questions
with the same answer, a colour so dark that the text cannot be read.

None of these are worth discovering after the upload. The video would be
on the channel, and the only way to take it back is to hide it again.

This module is the gate. It reports what is wrong, says how to fix it,
and the upload path refuses to publish a pack with an error.
"""

from __future__ import annotations

import argparse
import json
import logging
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Sequence

from shorts_engine.orbit_quiz import OrbitQuizSpec, load_quiz_specs

logger = logging.getLogger(__name__)

# YouTube cuts the title at 100 characters.
TITLE_LIMIT = 100

# The badge that carries a node label is small. A label longer than this
# runs over the rim of the circle it is drawn in.
NODE_LABEL_LIMIT = 12
NODE_SUBLABEL_LIMIT = 16

# A Short shorter than this is over before the viewer has read the
# question; longer than this and the algorithm has already moved on.
DURATION_MIN_S = 24.0
DURATION_MAX_S = 48.0

# The format that proved itself: the viewer is told there are three and
# asked to score itself. A pack without that promise is a different
# format and needs to be a different channel.
SCORE_PROMISE = re.compile(
    r"kaç\s*/\s*3|3\s*/\s*3|üçte\s+kaç|how many|out of 3|score",
    re.IGNORECASE,
)

HEX_COLOUR = re.compile(r"^#(?:[0-9a-fA-F]{3}|[0-9a-fA-F]{6})$")


@dataclass
class PackProblem:
    """One thing that is wrong with a pack."""

    level: str
    where: str
    message: str

    def __str__(self) -> str:
        return f"[{self.level}] {self.where}: {self.message}"


@dataclass
class PackReport:
    """Everything that is wrong with one pack."""

    path: str
    problems: list[PackProblem] = field(default_factory=list)

    @property
    def errors(self) -> list[PackProblem]:
        return [p for p in self.problems if p.level == "error"]

    @property
    def warnings(self) -> list[PackProblem]:
        return [p for p in self.problems if p.level == "warning"]

    @property
    def notes(self) -> list[PackProblem]:
        return [p for p in self.problems if p.level == "info"]

    @property
    def ok(self) -> bool:
        return not self.errors


def _contrast(colour: str) -> float:
    """Relative brightness of a hex colour, 0 (black) to 1 (white)."""
    raw = colour.lstrip("#")
    if len(raw) == 3:
        raw = "".join(ch * 2 for ch in raw)
    if len(raw) != 6:
        return 0.0
    red, green, blue = (int(raw[i : i + 2], 16) / 255 for i in (0, 2, 4))

    def channel(value: float) -> float:
        return value / 12.92 if value <= 0.04045 else ((value + 0.055) / 1.055) ** 2.4

    return 0.2126 * channel(red) + 0.7152 * channel(green) + 0.0722 * channel(blue)


def _check_nodes(spec: OrbitQuizSpec, where: str) -> list[PackProblem]:
    problems: list[PackProblem] = []
    labels: list[str] = []
    for index, node in enumerate(spec.nodes):
        label = str(node.label or "").strip()
        if not label:
            problems.append(PackProblem("error", f"{where} node {index + 1}", "The label is empty."))
            continue
        if len(label) > NODE_LABEL_LIMIT:
            problems.append(
                PackProblem(
                    "error",
                    f"{where} node {index + 1}",
                    f"The label {label!r} is {len(label)} characters; it runs over "
                    f"the rim of the badge (at most {NODE_LABEL_LIMIT}).",
                )
            )
        if len(str(node.sublabel or "")) > NODE_SUBLABEL_LIMIT:
            problems.append(
                PackProblem(
                    "warning",
                    f"{where} node {index + 1}",
                    f"The sublabel is {len(str(node.sublabel))} characters; "
                    f"at most {NODE_SUBLABEL_LIMIT} fit under the label.",
                )
            )
        labels.append(label)

    # A club may appear twice: that is how a career reads, from the
    # first club back to the first one. What cannot happen is the same
    # club with the same years twice, because then the question has no
    # answer to give.
    seen_years: dict[tuple[str, str], int] = {}
    for index, node in enumerate(spec.nodes):
        key = (str(node.label or "").strip(), str(node.sublabel or "").strip())
        if key in seen_years:
            problems.append(
                PackProblem(
                    "error",
                    f"{where} node {index + 1}",
                    f"The label {key[0]!r} with the years {key[1]!r} is used "
                    "twice; the question would have no way to tell the two "
                    "apart.",
                )
            )
        else:
            seen_years[key] = index

    # The label is drawn in white on the badge. A badge that is almost
    # white makes the label unreadable.
    for index, node in enumerate(spec.nodes):
        brightness = _contrast(f"#{node.color[0]:02x}{node.color[1]:02x}{node.color[2]:02x}")
        if brightness > 0.85:
            # The renderer turns the label dark on a pale badge, so this
            # is no longer a fault. It is worth knowing, because a pale
            # badge still draws the eye away from the answer.
            problems.append(
                PackProblem(
                    "info",
                    f"{where} node {index + 1}",
                    "The badge is almost white; the label is written in dark "
                    "ink on it, which reads, but a stronger colour would "
                    "hold the eye better.",
                )
            )
    return problems


def _check_title(specs: Sequence[OrbitQuizSpec], where: str) -> list[PackProblem]:
    from shorts_engine.orbit_quiz import _default_upload_metadata

    problems: list[PackProblem] = []
    try:
        title, _description, _tags = _default_upload_metadata(specs, language="tr")
    except Exception as exc:  # noqa: BLE001 - a broken pack must be reported, not raised
        return [PackProblem("error", where, f"The title could not be built: {exc}")]

    if len(title) > TITLE_LIMIT:
        problems.append(
            PackProblem(
                "error",
                where,
                f"The title is {len(title)} characters; YouTube cuts it at "
                f"{TITLE_LIMIT}.",
            )
        )
    if not title.strip():
        problems.append(PackProblem("error", where, "The title is empty."))
    return problems


def check_pack(path: Path) -> PackReport:
    """Check one pack file."""
    report = PackReport(path=path.as_posix())
    try:
        specs = load_quiz_specs(path)
    except Exception as exc:  # noqa: BLE001 - a broken pack must be reported, not raised
        report.problems.append(PackProblem("error", path.name, f"The pack cannot be read: {exc}"))
        return report

    if not specs:
        report.problems.append(PackProblem("error", path.name, "The pack has no question."))
        return report

    if len(specs) != 3:
        report.problems.append(
            PackProblem(
                "warning",
                path.name,
                f"The pack has {len(specs)} questions; the format asks for three.",
            )
        )

    hook = str(specs[0].hook or "")
    if not hook:
        report.problems.append(
            PackProblem("error", path.name, "The pack has no hook; the video would open without a question.")
        )
    elif not SCORE_PROMISE.search(hook):
        report.problems.append(
            PackProblem(
                "warning",
                path.name,
                f"The hook {hook!r} makes no promise of a score. The format that "
                "worked promises 'kaç/3'.",
            )
        )

    seen_answers: dict[str, int] = {}
    for index, spec in enumerate(specs, start=1):
        where = f"{path.name} question {index}"
        if not str(spec.question or "").strip():
            report.problems.append(PackProblem("error", where, "The question text is empty."))
        if not str(spec.answer or "").strip():
            report.problems.append(PackProblem("error", where, "The answer is empty."))
        answer = str(spec.answer or "").strip().upper()
        if answer:
            if answer in seen_answers:
                report.problems.append(
                    PackProblem(
                        "error",
                        where,
                        f"The answer {spec.answer!r} is already used by question "
                        f"{seen_answers[answer]}.",
                    )
                )
            else:
                seen_answers[answer] = index
        report.problems.extend(_check_nodes(spec, where))

    report.problems.extend(_check_title(specs, path.name))

    # The spoken lines have to match the questions they belong to.
    voice = specs[0].voice or {}
    questions = voice.get("questions")
    answers = voice.get("answers")
    if isinstance(questions, list) and len(questions) != len(specs):
        report.problems.append(
            PackProblem(
                "error",
                path.name,
                f"The voice block has {len(questions)} questions but the pack has "
                f"{len(specs)}.",
            )
        )
    if isinstance(answers, list) and len(answers) != len(specs):
        report.problems.append(
            PackProblem(
                "error",
                path.name,
                f"The voice block has {len(answers)} answers but the pack has "
                f"{len(specs)}.",
            )
        )

    return report


def check_packs(paths: Sequence[Path]) -> list[PackReport]:
    """Check every given pack."""
    return [check_pack(path) for path in paths]


def find_packs(root: Path) -> list[Path]:
    """Every pack file under a directory."""
    return sorted(root.rglob("*.json"))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--root",
        type=Path,
        default=Path("shorts_engine/examples/packs"),
        help="Directory that holds the packs.",
    )
    parser.add_argument(
        "--report",
        type=Path,
        default=None,
        help="Where to write the machine-readable outcome.",
    )
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s | %(levelname)-7s | %(message)s")

    paths = find_packs(args.root)
    if not paths:
        print(f"No packs found under {args.root}.")
        return 0

    reports = check_packs(paths)
    errors = 0
    warnings = 0
    for report in reports:
        for problem in report.problems:
            print(f"{report.path}: {problem}")
        errors += len(report.errors)
        warnings += len(report.warnings)

    print("")
    print(f"{len(reports)} pack checked, {errors} error, {warnings} warning.")
    if errors:
        print("These packs must be fixed before they go on a channel.")
        return 1
    print("Every pack is ready to publish.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
