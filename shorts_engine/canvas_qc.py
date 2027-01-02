"""Check a canvas short before it is rendered and put on the channel.

The Canvas channel draws its pictures by hand, in code, and that is
what makes the channel good: a physics toy that nobody has seen before.
It is also what makes it dangerous. Every other channel ships a file
that came out of a tool, and the file can be read back and questioned.
A canvas short is a page of JavaScript, and a page of JavaScript that
looks right can still draw the wrong thing.

The mistakes that have actually reached the channel are of a few kinds:

* A riddle shows its answer in the colour of a ball that is not the one
  being asked about, so the viewer is asked a question that has no
  right answer.
* A video says a cell divides and never divides it.
* A video asks which ball falls first and no ball ever falls.
* A video asks for the same long sound on every frame of a reveal, so
  dozens of them land on top of each other and the answer comes out as
  a hiss.
* A video is a picture of a table: nothing on it ever moves.

None of these can be caught by reading the source, and none of them can
be caught by watching the finished upload either, because by then it
is on the channel for good. So the drawing is executed here, with a
recording canvas in place of the real one, and the facts it produces
are read:

* which text was drawn, in which colour, at which size and place;
* which shapes were filled, and where they were;
* which sound effects the drawing asked for, and when;
* how much of the picture moved from one frame to the next.

The thresholds are set from the videos that are already on the channel.
Those videos are the quality bar: a new drawing has to be as alive and
as loud as the ones people watched, and the ones that are allowed to
be quiet are the ones whose quiet is the point.
"""
from __future__ import annotations

import json
import logging
import re
import shutil
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

CANVAS_ROOT = Path("canvas_shorts")
AUDIT_SCRIPT = CANVAS_ROOT / "audit.js"

# The picture is nine by sixteen, drawn at this size.
CANVAS_WIDTH = 720
CANVAS_HEIGHT = 1280

# A short that holds a viewer. The canvas animations run from twenty to
# forty-five seconds.
MIN_DURATION_S = 20.0
MAX_DURATION_S = 45.0

# How much of the picture has to change in a second. A video that only
# redraws the same words on the same background is a slide, not a
# short. The quietest video already on the channel moves about six
# hundred pixels a second; the bar is set well below that, so a drawing
# that has stopped moving is caught long before it reaches the channel.
MIN_PICTURE_CHURN_PX_PER_SECOND = 200.0

# And something has to move at all. This is a floor under the rule
# above, for the case where the picture changes without anything on it
# travelling anywhere.
MIN_MOVED_SHAPES_PER_SECOND = 2.0

# A short that makes no sound at all is a silent video. Every video on
# this channel says what happens out loud.
MIN_AUDIO_EVENTS = 1

# The length of each sound the synthesiser makes. Two of the same sound
# closer together than its length land on top of each other, and the
# result is a hiss instead of an effect.
#
# The short ones are different. A tick is a click: the polyrhythm
# videos stack sixteen of them on purpose, and that texture is the
# whole point of the video. Those are allowed to overlap.
SOUND_LENGTH_S: dict[str, float] = {
    "tick": 0.03,
    "whoosh": 0.16,
    "beep": 0.12,
    "ding": 0.28,
    "ring_up": 0.35,
    "boom": 0.55,
    "win": 0.5,
}
# Below this length a sound is a click, and clicks are allowed to pile
# up. Above it, the sound has a body, and two bodies at once is noise.
TEXTURE_SOUND_MAX_S = 0.10

# The text has to stay inside the picture. A line that runs past the
# edge of the frame is cut off, and the viewer never sees the question.
TEXT_MARGIN_PX = 2.0

# How much writing a second is too much. A title and a counter at the
# top and bottom of the picture, held for the length of the video,
# come to well under this. A drawing that fills its frame with words
# goes over it, and that drawing is a page of text with some movement
# in it rather than an animation.
MAX_TEXT_AREA_SHARE = 0.18
MAX_TEXT_CHARS_AT_ONCE = 150

# A lesson is a different thing from an animation. A chess lesson
# names the pieces on the board and writes the three ideas of the
# opening under them; that writing is the lesson, and a viewer who
# wanted a satisfying animation is not watching this channel. The
# lesson therefore gets its own limit. The area of the picture the
# writing covers stays the same for both: words that swallow the
# board are a page of text in either case.
LESSON_MAX_TEXT_CHARS_AT_ONCE = 320

# How much of one video may be the same as another video of the same
# drawing. A drawing that is queued twice with different seeds has to
# give two different videos; a copy of a video reaches nobody, because
# YouTube has already shown it to the people it was shown to.
MAX_SHARE_OF_IDENTICAL_FRAMES = 0.90

# A colour written on the screen has to be one of the colours the
# drawing itself uses, or the viewer is asked to match two things that
# have nothing to do with each other.
_HEX_RE = re.compile(r"^#[0-9a-fA-F]{6}$")
_RGB_RE = re.compile(r"^rgba?\(\s*(\d+)\s*,\s*(\d+)\s*,\s*(\d+)")


def _hex_to_rgb(value: str) -> tuple[int, int, int] | None:
    if _HEX_RE.match(value):
        n = int(value[1:], 16)
        return ((n >> 16) & 255, (n >> 8) & 255, n & 255)
    m = _RGB_RE.match(value)
    if m:
        return (int(m.group(1)), int(m.group(2)), int(m.group(3)))
    return None


@dataclass
class CanvasProblem:
    """One thing that is wrong with a canvas drawing."""

    level: str
    message: str

    def __str__(self) -> str:
        return f"[{self.level}] {self.message}"


@dataclass
class CanvasReport:
    """What the check found in one drawing."""

    folder: str
    seed: int
    problems: list[CanvasProblem] = field(default_factory=list)
    stats: dict[str, Any] = field(default_factory=dict)

    @property
    def errors(self) -> list[CanvasProblem]:
        return [p for p in self.problems if p.level == "error"]

    @property
    def warnings(self) -> list[CanvasProblem]:
        return [p for p in self.problems if p.level == "warning"]

    @property
    def ok(self) -> bool:
        return not self.errors

    def summary(self) -> str:
        if self.ok and not self.warnings:
            return f"{self.folder} (seed {self.seed}): passed"
        lines = [f"{self.folder} (seed {self.seed}): {len(self.errors)} error(s)"]
        for problem in self.problems:
            lines.append(f"  {problem}")
        return "\n".join(lines)


def node_binary() -> str | None:
    """The Node that runs the drawing, if this machine has one."""
    return shutil.which("node")


def run_drawing(folder: str, seed: int = 42, timeout: float = 180.0) -> dict[str, Any]:
    """Run a canvas drawing and return what it did.

    The drawing is executed by `canvas_shorts/audit.js`, which puts a
    recording canvas in place of the real one. Nothing is rendered to
    a picture; the point is to read the decisions the drawing makes.
    """
    exe = node_binary()
    if exe is None:
        raise RuntimeError("node is not installed; the canvas drawing cannot be checked")
    root = Path(__file__).resolve().parent.parent
    script = root / "canvas_shorts" / "audit.js"
    if not script.exists():
        raise RuntimeError(f"{script} is missing; the canvas drawing cannot be checked")
    proc = subprocess.run(
        [exe, str(script), folder, "--seed", str(seed), "--json"],
        cwd=root,
        capture_output=True,
        text=True,
        timeout=timeout,
    )
    if proc.returncode != 0:
        raise RuntimeError(
            f"{folder} could not be run: {(proc.stderr or proc.stdout).strip()[-400:]}"
        )
    try:
        return json.loads(proc.stdout)
    except json.JSONDecodeError as exc:
        raise RuntimeError(f"{folder} did not report anything that could be read: {exc}") from exc


def _check_duration(report: CanvasReport, data: dict[str, Any]) -> None:
    frames = int(data.get("auditedFrames") or 0)
    fps = int(data.get("fps") or 60) or 60
    if frames <= 0:
        report.problems.append(CanvasProblem("error", "The drawing produced no frames."))
        return
    duration = frames / fps
    report.stats["duration_s"] = round(duration, 2)
    if duration < MIN_DURATION_S:
        report.problems.append(
            CanvasProblem(
                "error",
                f"The video is {duration:.1f}s long. A short on this channel is at "
                f"least {MIN_DURATION_S:.0f}s.",
            )
        )
    if duration > MAX_DURATION_S:
        report.problems.append(
            CanvasProblem(
                "error",
                f"The video is {duration:.1f}s long. A short on this channel is at "
                f"most {MAX_DURATION_S:.0f}s.",
            )
        )


def _check_motion(report: CanvasReport, data: dict[str, Any]) -> None:
    """The picture has to be alive.

    Two numbers say whether it is. The first is how much of the picture
    travels in a second: a ball rolling across the frame moves hundreds
    of pixels a second, a needle on a dial moves a few. The second is
    how many shapes move at all.
    """
    motion = data.get("motion") or {}
    churn = float(motion.get("totalMovedPxPerSecond") or 0.0)
    moved = float(motion.get("movedPrimitivesPerSecond") or 0.0)
    report.stats["picture_churn_px_per_s"] = churn
    report.stats["moved_shapes_per_s"] = moved
    if churn < MIN_PICTURE_CHURN_PX_PER_SECOND:
        report.problems.append(
            CanvasProblem(
                "error",
                f"The picture hardly moves ({churn:.0f} pixels a second). This is "
                "a picture of a table, not an animation.",
            )
        )
    if moved < MIN_MOVED_SHAPES_PER_SECOND:
        report.problems.append(
            CanvasProblem(
                "error",
                f"Nothing on the picture moves ({moved:.1f} shapes a second).",
            )
        )


def _check_audio(report: CanvasReport, data: dict[str, Any]) -> None:
    """The video has to be heard, and it has to be heard properly."""
    audio = data.get("audio") or []
    report.stats["audio_events"] = len(audio)
    if len(audio) < MIN_AUDIO_EVENTS:
        report.problems.append(
            CanvasProblem(
                "error",
                "The video makes no sound. A short on this channel says what "
                "happens out loud.",
            )
        )
        return

    # Two of the same sound closer together than the sound lasts land
    # on top of each other, and the result is a hiss. A click is
    # allowed to pile up; a sound with a body is not.
    for kind in sorted({e.get("type") for e in audio if e.get("type")}):
        length = SOUND_LENGTH_S.get(str(kind), 0.3)
        if length <= TEXTURE_SOUND_MAX_S:
            continue
        times = sorted(float(e.get("t") or 0.0) for e in audio if e.get("type") == kind)
        for previous, current in zip(times, times[1:]):
            if current - previous < length:
                report.problems.append(
                    CanvasProblem(
                        "error",
                        f"The {kind!r} sound is asked for {current - previous:.3f}s "
                        f"after the last one, but it lasts {length:.2f}s. It lands "
                        "on top of itself and turns into a hiss.",
                    )
                )
                break


def _check_text_inside_the_frame(report: CanvasReport, data: dict[str, Any]) -> None:
    """Every line of text has to be readable inside the picture."""
    offenders: dict[str, int] = {}
    for frame in data.get("frames") or []:
        for text in frame.get("texts") or []:
            left = float(text.get("left") or 0.0)
            right = float(text.get("right") or 0.0)
            top = float(text.get("top") or 0.0)
            bottom = float(text.get("bottom") or 0.0)
            if (
                left < -TEXT_MARGIN_PX
                or right > CANVAS_WIDTH + TEXT_MARGIN_PX
                or top < -TEXT_MARGIN_PX
                or bottom > CANVAS_HEIGHT + TEXT_MARGIN_PX
            ):
                key = str(text.get("text") or "?")
                offenders[key] = offenders.get(key, 0) + 1
    for text, count in sorted(offenders.items()):
        report.problems.append(
            CanvasProblem(
                "error",
                f"The text {text!r} runs past the edge of the picture "
                f"({count} frames). The viewer never sees the whole of it.",
            )
        )


def _check_the_picture_is_not_mostly_text(
    report: CanvasReport,
    data: dict[str, Any],
    max_chars_at_once: int = MAX_TEXT_CHARS_AT_ONCE,
) -> None:
    """A short on this channel is watched, not read.

    The newer drawings drifted towards being pages of words with a
    little movement on them. A viewer who came for the movement left,
    and the channel lost the thing that made it worth watching. Two
    numbers say whether a drawing has gone that way: how much of the
    picture the writing covers, and how many words are on the screen
    at the same time. A title at the top, a counter at the bottom and
    a line of instruction in the middle are a handful of words and
    cover a few per cent of the frame. That is a caption, and it is
    fine. Words that fill the frame are not a caption; they are the
    picture, and the picture has nothing to watch.

    A lesson is read on purpose, so it is given a higher limit; see
    `LESSON_MAX_TEXT_CHARS_AT_ONCE`.
    """
    frames = data.get("frames") or []
    if not frames:
        return
    frame_area = float(CANVAS_WIDTH * CANVAS_HEIGHT)
    worst_area_share = 0.0
    most_chars_at_once = 0
    for frame in frames:
        covered = 0.0
        words: dict[str, int] = {}
        for text in frame.get("texts") or []:
            content = str(text.get("text") or "").strip()
            if content:
                words[content] = words.get(content, 0) + 1
            left = float(text.get("left") or 0.0)
            right = float(text.get("right") or 0.0)
            top = float(text.get("top") or 0.0)
            bottom = float(text.get("bottom") or 0.0)
            covered += max(0.0, right - left) * max(0.0, bottom - top)
        worst_area_share = max(worst_area_share, covered / frame_area)
        most_chars_at_once = max(
            most_chars_at_once, sum(len(w) * n for w, n in words.items())
        )
    report.stats["text_area_share"] = round(worst_area_share, 4)
    report.stats["text_chars_at_once"] = most_chars_at_once
    if worst_area_share > MAX_TEXT_AREA_SHARE:
        report.problems.append(
            CanvasProblem(
                "error",
                f"The writing covers {worst_area_share * 100:.0f}% of the picture. "
                "This is a page of words, not an animation to watch.",
            )
        )
    if most_chars_at_once > max_chars_at_once:
        report.problems.append(
            CanvasProblem(
                "error",
                f"There are {most_chars_at_once} characters of text on the screen "
                "at once. This is a page of words, not an animation to watch.",
            )
        )


def _check_the_answer_has_a_colour(report: CanvasReport, data: dict[str, Any]) -> None:
    """A quiz has to match a colour with an answer, and both have to be real.

    The drawing says what it means by the colour of the word it shows
    and the colour of the shape it lights up. If those two are not the
    same, the viewer is being asked a question that has no right answer.
    """
    frames = data.get("frames") or []
    contract = data.get("answerContract")
    if not frames or not contract:
        return
    answer = str(contract.get("answer") or "")
    expected = str(contract.get("color") or "")
    if not answer or not expected:
        return
    report.stats["answer_contract"] = {"answer": answer, "color": expected}

    expected_rgb = _hex_to_rgb(expected)
    if expected_rgb is None:
        report.problems.append(
            CanvasProblem("error", f"The answer colour {expected!r} is not a colour.")
        )
        return

    # Find the frame in which the answer is on the screen.
    shown_frames = [
        frame
        for frame in frames
        if any(str(t.get("text") or "") == answer for t in frame.get("texts") or [])
    ]
    if not shown_frames:
        report.problems.append(
            CanvasProblem(
                "error",
                f"The answer {answer!r} is never shown on the screen.",
            )
        )
        return

    frame = shown_frames[-1]
    # The answer has to be painted in the colour the drawing promised.
    painted = {
        str(t.get("color"))
        for t in frame.get("texts") or []
        if str(t.get("text") or "") == answer
    }
    painted_rgb = {_hex_to_rgb(c) for c in painted}
    if expected_rgb not in painted_rgb:
        report.problems.append(
            CanvasProblem(
                "error",
                f"The answer {answer!r} is painted in {sorted(painted)}, but the "
                f"drawing promised {expected}. The viewer is asked to match two "
                "things that do not go together.",
            )
        )

    # And the shape that is lit up has to be that colour too.
    ball_color = contract.get("ballColor")
    if ball_color:
        ball_rgb = _hex_to_rgb(str(ball_color))
        if ball_rgb is None:
            report.problems.append(
                CanvasProblem("error", f"The ball colour {ball_color!r} is not a colour.")
            )
        else:
            shapes = frame.get("colors") or []
            if not any(_hex_to_rgb(str(c or "")) == ball_rgb for c in shapes):
                report.problems.append(
                    CanvasProblem(
                        "error",
                        f"No shape in the colour {ball_color} is on the screen while "
                        f"the answer {answer!r} is shown. The colour of the answer "
                        "points at nothing.",
                    )
                )


def check_drawing(
    folder: str,
    seed: int = 42,
    timeout: float = 180.0,
    kind: str = "",
) -> CanvasReport:
    """Run one canvas drawing and report what is wrong with it.

    The kind says what the drawing is meant to be. A lesson is read
    and an animation is watched, and the two are measured differently.
    """
    report = CanvasReport(folder=folder, seed=seed)
    try:
        data = run_drawing(folder, seed, timeout=timeout)
    except Exception as exc:
        report.problems.append(CanvasProblem("error", f"The drawing could not be run: {exc}"))
        return report

    max_chars = (
        LESSON_MAX_TEXT_CHARS_AT_ONCE if kind == "lesson" else MAX_TEXT_CHARS_AT_ONCE
    )
    _check_duration(report, data)
    _check_motion(report, data)
    _check_audio(report, data)
    _check_the_picture_is_not_mostly_text(report, data, max_chars)
    _check_text_inside_the_frame(report, data)
    _check_the_answer_has_a_colour(report, data)
    return report


def _how_similar(first: list[int], second: list[int]) -> float:
    """How much of one video is the other one, from 0 to 1.

    Every frame of a drawing leaves a fingerprint behind: a short
    number that says what the picture looked like at that moment. Two
    runs of the same drawing with different seeds leave different
    fingerprints behind, and two runs that are really the same video
    leave the same ones. The share of frames whose fingerprints match
    is the share of the video that is a copy.
    """
    if not first or not second:
        return 0.0
    pairs = min(len(first), len(second))
    if pairs == 0:
        return 0.0
    same = sum(1 for a, b in zip(first[:pairs], second[:pairs]) if a == b)
    return same / pairs


def check_two_seeds_are_different(
    folder: str,
    seed_a: int,
    seed_b: int,
    timeout: float = 180.0,
) -> str | None:
    """The problem with publishing the same drawing twice, if there is one.

    The channel queues a drawing more than once with a different seed.
    That is meant to be two different videos, but a seed that the
    drawing does not read gives the same video twice. The second
    upload then reaches nobody: YouTube has already shown that video
    to the people it was shown to, and the channel is repeating
    itself. So the two runs are compared frame by frame.
    """
    try:
        first = run_drawing(folder, seed_a, timeout=timeout)
        second = run_drawing(folder, seed_b, timeout=timeout)
    except Exception as exc:
        return f"The two seeds of {folder} could not be compared: {exc}"

    share = _how_similar(
        list(first.get("fingerprints") or []),
        list(second.get("fingerprints") or []),
    )
    if share >= MAX_SHARE_OF_IDENTICAL_FRAMES:
        return (
            f"Seed {seed_a} and seed {seed_b} of {folder} produce the same "
            f"video: {share * 100:.0f}% of the frames are identical. The "
            "second one is a copy of the first, and a copy reaches "
            "nobody. The drawing has to read its seed."
        )
    return None


def check_queue(
    entries: list[dict[str, Any]],
    timeout: float = 180.0,
) -> list[CanvasReport]:
    """Check every drawing the channel is about to publish."""
    reports: list[CanvasReport] = []
    for entry in entries:
        folder = str(entry.get("folder") or "")
        seed = int(entry.get("seed") or 42)
        if not folder:
            continue
        reports.append(
            check_drawing(folder, seed, timeout=timeout, kind=str(entry.get("kind") or ""))
        )

    # The same drawing queued twice has to give two different videos.
    by_folder: dict[str, list[int]] = {}
    for entry in entries:
        folder = str(entry.get("folder") or "")
        if not folder:
            continue
        by_folder.setdefault(folder, []).append(int(entry.get("seed") or 42))
    for folder, seeds in by_folder.items():
        unique = sorted(set(seeds))
        if len(unique) < 2:
            continue
        for index, seed_a in enumerate(unique):
            for seed_b in unique[index + 1 :]:
                problem = check_two_seeds_are_different(
                    folder, seed_a, seed_b, timeout=timeout
                )
                if problem:
                    report = CanvasReport(folder=folder, seed=seed_b)
                    report.problems.append(CanvasProblem("error", problem))
                    reports.append(report)
    return reports


def main(argv: list[str] | None = None) -> int:
    import argparse

    parser = argparse.ArgumentParser(
        description="Check a canvas drawing before it is rendered and uploaded."
    )
    parser.add_argument("folder", nargs="?", help="The canvas_shorts folder to check.")
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--all", action="store_true", help="Check every drawing on the channel.")
    args = parser.parse_args(argv)

    if args.all:
        from shorts_engine.auto_canvas_upload import CANVAS_QUEUE

        reports = check_queue(CANVAS_QUEUE)
    elif args.folder:
        reports = [check_drawing(args.folder, args.seed)]
    else:
        parser.error("Give a folder or --all.")
        return 2

    failed = 0
    for report in reports:
        print(report.summary())
        if not report.ok:
            failed += 1
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
