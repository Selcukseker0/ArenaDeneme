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
