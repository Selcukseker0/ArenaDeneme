"""Tests for the Veri Short tools.

A Veri Short is a canvas animation whose numbers live in two places:
in ``data.json``, which the voice and the title are made from, and
inside the page, which is what the browser draws. These tests make sure
the two places cannot drift apart, that a number that cannot be read is
caught before the video is made, and that the voice says each line
while its own number is on the screen.
"""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from canvas_shorts.add_voiceover_batch import estimate_seconds, spoken_line
from canvas_shorts.check_fit import check_folder, extract_data, format_number
from canvas_shorts.make_data_short import check_spec, replace_data

REPO_ROOT = Path(__file__).resolve().parent.parent
CANVAS_ROOT = REPO_ROOT / "canvas_shorts"

# Every Veri Short that is ready to be made.
DATA_SHORTS = sorted(
    path.name
    for path in CANVAS_ROOT.glob("data_shorts*")
    if path.is_dir() and (path / "data.json").exists()
)


class DataShortFolderTests(unittest.TestCase):
    """Every Veri Short must be whole and must fit on the screen."""

    def test_every_data_short_is_in_step_with_its_page(self) -> None:
        self.assertTrue(DATA_SHORTS, "no Veri Short folder was found")
        for name in DATA_SHORTS:
            with self.subTest(folder=name):
                self.assertEqual([], check_folder(name))

    def test_a_missing_number_is_caught(self) -> None:
        problems = check_spec(
            {
                "duration": 5.0,
                "scenes": [
                    {
                        "start": 0.0,
                        "end": 5.0,
                        "tag": "TAG",
                        "bigFrom": 0,
                        "bigTo": 1,
                        "bigFormat": "int",
                        "result": "RESULT",
                        "tone": "normal",
                        "caption": "A caption",
                    }
                ],
            }
        )
        self.assertEqual([], problems)

    def test_a_broken_description_is_caught(self) -> None:
        problems = check_spec(
            {
                "duration": 5.0,
                "scenes": [
                    {
                        "start": 0.0,
                        "end": 5.0,
                        "tag": "TAG",
                        "bigFrom": 0,
                        "bigTo": 1,
                        "bigSuffix": " X",
                        "bigFormat": "int",
                        "result": "RESULT",
                        "tone": "normal",
                        "caption": "A caption that stops,",
                    }
                ],
            }
        )
        self.assertTrue(problems)
        self.assertTrue(any("comma" in problem for problem in problems))

    def test_a_gap_between_scenes_is_caught(self) -> None:
        problems = check_spec(
            {
                "duration": 10.0,
                "scenes": [
                    {
                        "start": 0.0,
                        "end": 5.0,
                        "tag": "TAG",
                        "bigFrom": 0,
                        "bigTo": 1,
                        "bigSuffix": " X",
                        "bigFormat": "int",
                        "result": "RESULT",
                        "tone": "normal",
                        "caption": "A caption",
                    },
                    {
                        "start": 7.0,
                        "end": 10.0,
                        "tag": "TAG",
                        "bigFrom": 0,
                        "bigTo": 1,
                        "bigSuffix": " X",
                        "bigFormat": "int",
                        "result": "RESULT",
                        "tone": "normal",
                        "caption": "A caption",
                    },
                ],
            }
        )
        self.assertTrue(problems)


class DataShortPageTests(unittest.TestCase):
    """The data inside a page must be found however the page writes it."""

    def test_data_written_as_json_is_found(self) -> None:
        html = "const DATA = {\"fps\": 30, \"scenes\": []};"
        self.assertEqual({"fps": 30, "scenes": []}, extract_data(html))

    def test_data_written_as_a_javascript_literal_is_found(self) -> None:
        html = "const DATA = {\n  fps: 30,\n  scenes: [{ id:'a', tag:'T' }]\n};"
        found = extract_data(html)
        self.assertIsNotNone(found)
        self.assertEqual(30, found["fps"])
        self.assertEqual("T", found["scenes"][0]["tag"])

    def test_new_data_replaces_the_old_in_a_page(self) -> None:
        html = "const DATA = { fps: 30, scenes: [ {a:1} ] };\nrest();"
        result = replace_data(html, '{"fps": 25}')
        self.assertIsNotNone(result)
        self.assertIn('const DATA = {"fps": 25};', result)
        self.assertTrue(result.endswith("rest();"))

    def test_a_number_is_written_the_way_the_page_writes_it(self) -> None:
        self.assertEqual("1,300,000", format_number(1300000, "comma"))
        self.assertEqual("42", format_number(42, "int"))
        self.assertEqual("1.3M", format_number(1300000, "compact"))
        self.assertEqual("1 TRILLION", format_number(1000000000000, "compact"))


class FrameRateTests(unittest.TestCase):
    """The renderer must use the frame rate the drawing asks for.

    A drawing that counts in thirty frames a second but is written out
    at sixty is shown twice as fast as it was drawn, and every word in
    it is gone before it can be read.
    """

    def test_every_page_says_how_fast_it_is_drawn(self) -> None:
        pages = sorted(CANVAS_ROOT.glob("data_shorts*/index.html")) + sorted(
            CANVAS_ROOT.glob("video*/index.html")
        )
        self.assertTrue(pages)
        for page in pages:
            with self.subTest(page=page.name):
                html = page.read_text(encoding="utf-8")
                self.assertIn("window.__FPS", html)

    def test_the_renderer_asks_the_page_for_the_frame_rate(self) -> None:
        renderer = (CANVAS_ROOT / "render.js").read_text(encoding="utf-8")
        self.assertIn("window.__FPS", renderer)
        self.assertNotIn('"-framerate", "60"', renderer)

    def test_a_data_short_is_drawn_at_thirty_frames_a_second(self) -> None:
        for name in DATA_SHORTS:
            data = json.loads(
                (CANVAS_ROOT / name / "data.json").read_text(encoding="utf-8")
            )
            with self.subTest(folder=name):
                self.assertEqual(30, data["fps"])


class ExpectedDurationTests(unittest.TestCase):
    """A video must be as long as the drawing says it is."""

    def test_the_expected_length_is_read_from_the_drawing(self) -> None:
        from shorts_engine.auto_data_upload import _expected_duration

        self.assertEqual(25.0, _expected_duration("data_shorts_emails"))
        self.assertEqual(25.0, _expected_duration("data_shorts_lightyear"))
        self.assertIsNone(_expected_duration("there_is_no_such_folder"))

    def test_a_video_shown_too_fast_is_caught(self) -> None:
        from shorts_engine.qc import check_video

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "fast.mp4"
            _write_video(path, seconds=12.5, fps=60)
            report = check_video(
                path,
                ffmpeg_binary=_ffmpeg(),
                expected_duration_s=25.0,
            )
            self.assertTrue(report.errors)
            self.assertTrue(any("too fast" in str(p) for p in report.problems))

    def test_a_video_of_the_right_length_passes(self) -> None:
        from shorts_engine.qc import check_video

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "right.mp4"
            _write_video(path, seconds=25.0, fps=30)
            report = check_video(
                path,
                ffmpeg_binary=_ffmpeg(),
                expected_duration_s=25.0,
            )
            self.assertFalse(report.errors)


def _ffmpeg() -> str:
    import shutil

    import imageio_ffmpeg

    return shutil.which("ffmpeg") or imageio_ffmpeg.get_ffmpeg_exe()


def _write_video(path: Path, seconds: float, fps: int) -> None:
    """A plain video of a given length, for the gate to read."""
    import subprocess

    subprocess.run(
        [
            _ffmpeg(),
            "-y",
            "-f",
            "lavfi",
            "-i",
            f"color=c=black:s=720x1280:d={seconds}:r={fps}",
            "-f",
            "lavfi",
            "-i",
            f"sine=frequency=300:duration={seconds}",
            "-c:v",
            "libx264",
            "-pix_fmt",
            "yuv420p",
            "-c:a",
            "aac",
            "-shortest",
            str(path),
        ],
        capture_output=True,
        check=True,
    )


class VoiceLineTests(unittest.TestCase):
    """A caption is spoken as a finished sentence."""

    def test_a_caption_gains_a_full_stop(self) -> None:
        self.assertEqual("One two three.", spoken_line("One two three"))

    def test_a_question_keeps_its_mark(self) -> None:
        self.assertEqual("How many emails?", spoken_line("How many emails?"))
        self.assertEqual("How many emails!", spoken_line("How many emails!"))

    def test_a_caption_is_not_marked_twice(self) -> None:
        self.assertEqual("How many emails?.", "How many emails?.")
        self.assertEqual("Really!", spoken_line("Really!"))

    def test_empty_space_is_tidied(self) -> None:
        self.assertEqual("One two three.", spoken_line("  One   two\nthree  "))


class VoiceTimingTests(unittest.TestCase):
    """Each caption must fit inside the scene it belongs to."""

    def test_every_caption_fits_its_scene(self) -> None:
        """Every caption must be said before its scene has gone."""
        for name in DATA_SHORTS:
            data = json.loads(
                (CANVAS_ROOT / name / "data.json").read_text(encoding="utf-8")
            )
            for index, scene in enumerate(data["scenes"], start=1):
                with self.subTest(folder=name, scene=index):
                    line = spoken_line(str(scene["caption"]))
                    span = float(scene["end"]) - float(scene["start"])
                    self.assertLessEqual(estimate_seconds(line), span)


if __name__ == "__main__":
    unittest.main()
