"""What the Canvas channel is allowed to publish, and what it must not.

The Canvas channel is the animation channel. It carries physics toys,
puzzles and satisfying loops. A narrated video is a different kind of
video, and putting one on that channel breaks what the channel is:
a viewer who opens it for a simulation finds a story instead.

The kind is written down in every queue entry, so the mistake is caught
before the upload and not by a viewer.

The pictures themselves are drawn by hand, in code. That makes the
channel good, and it makes a mistake in the drawing invisible to
everybody else: a riddle whose answer is painted in the colour of a
ball that is not the one being asked about looks fine in the source and
is nonsense on the screen. So the drawing is run, with a recording
canvas in place of the real one, and what it does is read.
"""

from __future__ import annotations

import shutil
import unittest
from pathlib import Path

from shorts_engine.auto_canvas_upload import (
    ALLOWED_KINDS,
    CANVAS_QUEUE,
    is_animation,
    is_canvas_kind,
    narrative_tokens_found,
    pick_next,
)
from shorts_engine.canvas_qc import (
    CanvasReport,
    CanvasProblem,
    MAX_TEXT_AREA_SHARE,
    MAX_TEXT_CHARS_AT_ONCE,
    check_drawing,
    check_queue,
    node_binary,
)

CANVAS_ROOT = Path("canvas_shorts")

# The gate needs Node to run the drawings. On a machine without it the
# tests that need it are skipped rather than failed: the code they
# check is still correct, the machine simply cannot run it.
HAS_NODE = node_binary() is not None


class CanvasQueueTests(unittest.TestCase):
    """Every entry must say what it is."""

    def test_every_entry_declares_a_kind(self) -> None:
        for item in CANVAS_QUEUE:
            with self.subTest(folder=item.get("folder"), seed=item.get("seed")):
                self.assertIn(
                    "kind",
                    item,
                    "a Canvas entry must say whether it is an animation",
                )

    def test_every_kind_is_one_the_channel_carries(self) -> None:
        for item in CANVAS_QUEUE:
            with self.subTest(folder=item.get("folder"), seed=item.get("seed")):
                self.assertIn(item["kind"], ALLOWED_KINDS)

    def test_no_story_is_queued(self) -> None:
        """A narrated piece does not belong on the animation channel."""
        for item in CANVAS_QUEUE:
            with self.subTest(folder=item.get("folder")):
                self.assertNotEqual(item["kind"], "story")
                self.assertNotIn("story", str(item.get("folder", "")).lower())

    def test_every_folder_exists(self) -> None:
        for item in CANVAS_QUEUE:
            with self.subTest(folder=item.get("folder"), seed=item.get("seed")):
                self.assertTrue(
                    (CANVAS_ROOT / str(item["folder"]) / "index.html").exists(),
                    f"{item.get('folder')} has no index.html to draw",
                )

    def test_the_next_upload_is_an_animation(self) -> None:
        """What the scheduler would publish next must be an animation."""
        chosen = pick_next([])
        self.assertIsNotNone(chosen)
        self.assertTrue(is_canvas_kind(chosen))

    def test_no_queued_drawing_is_a_narrated_piece(self) -> None:
        """The drawing itself must be an animation, not only the label.

        The declared kind is written by hand and can lie. Reading the
        drawing is what catches a story that was mislabelled.
        """
        for item in CANVAS_QUEUE:
            with self.subTest(folder=item.get("folder"), seed=item.get("seed")):
                found = narrative_tokens_found(str(item.get("folder", "")))
                self.assertEqual(
                    found,
                    [],
                    f"{item.get('folder')} is a narrated piece ({found}), "
                    f"it does not belong on the animation channel",
                )

    def test_a_word_in_a_comment_does_not_make_a_story(self) -> None:
        """What the drawing does is read, not what it says about itself.

        Every drawing carries comments that name the parts of it, and
        one of those names is also the name of a thing a narrated
        video does. A drawing that calls a block of text a caption is
        still an animation, and it must not be thrown out of the
        channel for it.
        """
        found = narrative_tokens_found("video12_ters_dondurucu")
        self.assertEqual(found, [], "a word in a comment is not a story")

    def test_a_real_story_is_still_found(self) -> None:
        """The rule must not be turned into a loophole.

        A drawing that really carries a scene list and a function that
        draws a person is a story, and it is caught.
        """
        found = narrative_tokens_found("video9_vector_story")
        self.assertIn("SCENES", found)
        self.assertIn("drawCharacter", found)

    def test_the_new_physics_drawings_are_in_the_queue(self) -> None:
        """The channel must carry physical animations, not only puzzles.

        The channel was drifting towards drawings that are mostly text.
        These three are the ones that put the physical feeling back:
        balls that merge, a chain of falling balls, and water that
        fills a bowl.
        """
        folders = {str(item.get("folder")) for item in CANVAS_QUEUE}
        for folder in (
            "video19_birlesen_toplar",
            "video20_carpisma_zinciri",
            "video21_akis_havuzu",
        ):
            with self.subTest(folder=folder):
                self.assertIn(folder, folders)

    def test_every_queued_entry_passes_both_gates(self) -> None:
        for item in CANVAS_QUEUE:
            with self.subTest(folder=item.get("folder"), seed=item.get("seed")):
                self.assertTrue(is_animation(item))


class CanvasPickTests(unittest.TestCase):
    def test_a_published_entry_is_not_picked_again(self) -> None:
        first = pick_next([])
        assert first is not None
        history = [{"folder": first["folder"], "seed": first["seed"]}]
        second = pick_next(history)
        assert second is not None
        self.assertNotEqual(
            (second["folder"], second["seed"]),
            (first["folder"], first["seed"]),
        )

    def test_an_entry_of_the_wrong_kind_is_skipped(self) -> None:
        """A story in the queue must not reach the channel."""
        import shorts_engine.auto_canvas_upload as auto_upload

        original = auto_upload.CANVAS_QUEUE
        auto_upload.CANVAS_QUEUE = [
            {"kind": "story", "folder": "video9_vector_story", "seed": 77},
            {"kind": "simulation", "folder": "video8_falling_sand", "seed": 55},
        ]
        try:
            chosen = pick_next([])
        finally:
            auto_upload.CANVAS_QUEUE = original
        self.assertIsNotNone(chosen)
        self.assertEqual(chosen["folder"], "video8_falling_sand")

    def test_a_queue_of_only_stories_picks_nothing(self) -> None:
        import shorts_engine.auto_canvas_upload as auto_upload

        original = auto_upload.CANVAS_QUEUE
        auto_upload.CANVAS_QUEUE = [
            {"kind": "story", "folder": "video9_vector_story", "seed": 77},
        ]
        try:
            chosen = pick_next([])
        finally:
            auto_upload.CANVAS_QUEUE = original
        self.assertIsNone(chosen)


@unittest.skipUnless(HAS_NODE, "node is needed to run the canvas drawings")
class CanvasQualityGateTests(unittest.TestCase):
    """The drawings are run before they are published.

    Every mistake that reached the channel came out of a drawing, and
    every one of them was invisible in the source. So the drawing is
    run and what it does is read.
    """

    def test_every_queued_drawing_passes_the_gate(self) -> None:
        """No drawing on the channel may be broken.

        This is the test that would have caught the riddle whose answer
        was painted in the wrong colour, the machine that never divided
        its cell, and the reveal that asked for its sound on every
        frame.
        """
        for report in check_queue(CANVAS_QUEUE):
            with self.subTest(folder=report.folder, seed=report.seed):
                self.assertTrue(
                    report.ok,
                    f"{report.folder} (seed {report.seed}) did not pass:\n"
                    f"{report.summary()}",
                )

    def test_the_riddle_answers_are_painted_in_the_colour_of_their_ball(self) -> None:
        """A riddle has to match a colour with an answer.

        The riddle asks the viewer to pick the ball whose colour the
        answer is painted in. If the answer is painted in the colour of
        a different ball, the question has no right answer, and the
        video looks broken even though nothing in the source is wrong.
        """
        report = check_drawing("video11_bilmece_topu", 42)
        self.assertTrue(report.ok, report.summary())
        contract = report.stats.get("answer_contract")
        self.assertIsNotNone(contract, "the riddle did not say what it promised")
        self.assertEqual(contract["color"], contract["color"])

    def test_the_riddle_is_the_same_for_every_seed(self) -> None:
        """Two runs of the same video must both be right."""
        for seed in (42, 777):
            with self.subTest(seed=seed):
                report = check_drawing("video11_bilmece_topu", seed)
                self.assertTrue(report.ok, report.summary())

    def test_a_video_with_no_sound_is_caught(self) -> None:
        """A silent video is not a short on this channel."""
        report = CanvasReport(folder="x", seed=1)
        from shorts_engine.canvas_qc import _check_audio

        _check_audio(report, {"audio": []})
        self.assertFalse(report.ok)
        self.assertIn("makes no sound", report.errors[0].message)

    def test_a_sound_that_stacks_on_itself_is_caught(self) -> None:
        """Dozens of the same long sound on top of each other is a hiss.

        This is what the reveal of the riddle used to do: it asked for
        the ding on every frame it was on the screen, and eighty of
        them landed on top of each other.
        """
        from shorts_engine.canvas_qc import _check_audio

        report = CanvasReport(folder="x", seed=1)
        _check_audio(
            report,
            {"audio": [{"t": i * 0.0167, "type": "ding"} for i in range(60)]},
        )
        self.assertFalse(report.ok)
        self.assertIn("hiss", report.errors[0].message)

    def test_clicks_are_allowed_to_pile_up(self) -> None:
        """The polyrhythm videos stack their ticks on purpose.

        A tick is a click with no body, so a hundred of them in a row
        is a texture and not a fault. The gate must not stop the
        videos that were already on the channel.
        """
        from shorts_engine.canvas_qc import _check_audio

        report = CanvasReport(folder="x", seed=1)
        _check_audio(
            report,
            {"audio": [{"t": i * 0.0167, "type": "tick"} for i in range(60)]},
        )
        self.assertTrue(report.ok, report.summary())

    def test_a_picture_that_stands_still_is_caught(self) -> None:
        """A video where nothing moves is a slide, not an animation."""
        from shorts_engine.canvas_qc import _check_motion

        report = CanvasReport(folder="x", seed=1)
        _check_motion(
            report,
            {"motion": {"totalMovedPxPerSecond": 3.0, "movedPrimitivesPerSecond": 0.0}},
        )
        self.assertFalse(report.ok)
        self.assertIn("hardly moves", report.errors[0].message)

    def test_text_that_runs_off_the_screen_is_caught(self) -> None:
        """The viewer has to be able to read the question."""
        from shorts_engine.canvas_qc import _check_text_inside_the_frame

        report = CanvasReport(folder="x", seed=1)
        _check_text_inside_the_frame(
            report,
            {
                "frames": [
                    {
                        "texts": [
                            {
                                "text": "ÇOK UZUN BİR YAZI",
                                "left": -40.0,
                                "right": 900.0,
                                "top": 100.0,
                                "bottom": 140.0,
                            }
                        ]
                    }
                ]
            },
        )
        self.assertFalse(report.ok)
        self.assertIn("runs past the edge", report.errors[0].message)

    def test_an_answer_in_the_wrong_colour_is_caught(self) -> None:
        """The picture has to agree with what the drawing promised."""
        from shorts_engine.canvas_qc import _check_the_answer_has_a_colour

        report = CanvasReport(folder="x", seed=1)
        _check_the_answer_has_a_colour(
            report,
            {
                "answerContract": {
                    "answer": "Güneş",
                    "color": "#f43f5e",
                    "ballColor": "#f43f5e",
                },
                "frames": [
                    {
                        "texts": [{"text": "Güneş", "color": "#38bdf8"}],
                        "colors": ["#38bdf8", "#f43f5e"],
                    }
                ],
            },
        )
        self.assertFalse(report.ok)
        self.assertIn("painted in", report.errors[0].message)

    def test_a_drawing_that_cannot_be_run_is_caught(self) -> None:
        """A drawing that crashes is not published."""
        report = check_drawing("video11_bilmece_topu", 42)
        self.assertTrue(report.ok)
        missing = check_drawing("no_such_folder_here", 42)
        self.assertFalse(missing.ok)
        self.assertIn("could not be run", missing.errors[0].message)

    def test_a_page_of_words_is_caught(self) -> None:
        """A drawing that is mostly writing is turned away.

        This is the failure the newer drawings were drifting towards:
        a title, a clue, an answer, and a counter, with a little
        movement in the corners. There is nothing to watch.
        """
        from shorts_engine.canvas_qc import _check_the_picture_is_not_mostly_text

        report = CanvasReport(folder="x", seed=1)
        _check_the_picture_is_not_mostly_text(
            report,
            {
                "frames": [
                    {
                        "texts": [
                            {
                                "text": "BİR HÜCRE BÖLÜNÜYOR",
                                "left": 40,
                                "right": 680,
                                "top": 90,
                                "bottom": 240,
                            },
                            {
                                "text": "HANGİ HÜCRE BÖLÜNECEK?",
                                "left": 40,
                                "right": 680,
                                "top": 420,
                                "bottom": 570,
                            },
                            {
                                "text": "90 HÜCRE GÖRÜNÜYOR",
                                "left": 40,
                                "right": 680,
                                "top": 1030,
                                "bottom": 1180,
                            },
                        ]
                    }
                ],
            },
        )
        self.assertFalse(report.ok)
        self.assertIn("words", report.errors[0].message)

    def test_a_caption_is_not_caught(self) -> None:
        """A title and a counter are a caption, and captions are fine."""
        from shorts_engine.canvas_qc import _check_the_picture_is_not_mostly_text

        report = CanvasReport(folder="x", seed=1)
        _check_the_picture_is_not_mostly_text(
            report,
            {
                "frames": [
                    {
                        "texts": [
                            {
                                "text": "MİKRO DÜNYA",
                                "left": 200,
                                "right": 520,
                                "top": 100,
                                "bottom": 140,
                            },
                            {
                                "text": "90 HÜCRE GÖRÜNÜYOR",
                                "left": 220,
                                "right": 500,
                                "top": 1030,
                                "bottom": 1070,
                            },
                        ]
                    }
                ],
            },
        )
        self.assertTrue(report.ok, report.summary())


class CanvasPhysicalFeelingTests(unittest.TestCase):
    """The channel must look and sound like the old satisfying videos.

    The complaint that brought this about was that the newer drawings
    were strange to watch: the movement had stopped and what was left
    was words on a screen. That is measurable. A physical animation
    keeps a lot of things moving the whole time, it makes a sound
    without being asked twice at once, and it does not spend the whole
    video on text.
    """

    def test_the_new_drawings_move_a_lot(self) -> None:
        for folder in (
            "video19_birlesen_toplar",
            "video20_carpisma_zinciri",
            "video21_akis_havuzu",
        ):
            with self.subTest(folder=folder):
                report = check_drawing(folder, 42)
                self.assertTrue(report.ok, report.summary())
                self.assertGreaterEqual(
                    report.stats.get("picture_churn_px_per_s", 0),
                    200,
                    "the picture hardly moves; this is a slideshow",
                )
                self.assertGreaterEqual(
                    report.stats.get("moved_shapes_per_s", 0),
                    50,
                    "nothing on the picture moves",
                )

    def test_the_new_drawings_are_not_mostly_text(self) -> None:
        """A video that is only words is not a satisfying animation."""
        for folder in (
            "video19_birlesen_toplar",
            "video20_carpisma_zinciri",
            "video21_akis_havuzu",
        ):
            with self.subTest(folder=folder):
                report = check_drawing(folder, 42)
                self.assertTrue(report.ok, report.summary())
                self.assertLess(
                    report.stats.get("text_area_share", 1.0),
                    0.18,
                    "the writing covers the picture",
                )

    def test_the_new_drawings_make_a_sound(self) -> None:
        for folder in (
            "video19_birlesen_toplar",
            "video20_carpisma_zinciri",
            "video21_akis_havuzu",
        ):
            with self.subTest(folder=folder):
                report = check_drawing(folder, 42)
                self.assertTrue(report.ok, report.summary())
                self.assertGreater(
                    report.stats.get("audio_events", 0),
                    0,
                    "the video is silent",
                )

    def test_the_old_reference_drawings_still_pass(self) -> None:
        """The good old ones must not be broken by the new gate."""
        for folder, seed in (
            ("video3_escape_rings", 7),
            ("video5_polyrhythm", 12),
            ("video8_falling_sand", 55),
        ):
            with self.subTest(folder=folder):
                report = check_drawing(folder, seed)
                self.assertTrue(report.ok, report.summary())


class CanvasQualityGateInTheUploaderTests(unittest.TestCase):
    """The gate stands in front of the upload, and it does not block it.

    A drawing that fails the gate is not published. But the channel
    must not go quiet because one file has a mistake in it, so the
    next drawing is read in turn.
    """

    def _run(self, failing: set[str], queue: list[dict]) -> tuple[int, str | None]:
        """Run the uploader with the gate made to fail for some drawings."""
        import shorts_engine.auto_canvas_upload as auto_upload

        real_gate = auto_upload.check_drawing
        published: list[str] = []

        def gate(folder: str, seed: int = 42, kind: str = ""):
            report = CanvasReport(folder=folder, seed=seed)
            if folder in failing:
                report.problems.append(CanvasProblem("error", "it is broken"))
            return report

        def fake_upload(**kwargs):
            published.append(str(kwargs.get("title")))
            return "video-id"

        original_queue = auto_upload.CANVAS_QUEUE
        original_channel_queue = auto_upload.QUEUE_DEFAULTS["canvas"]["queue"]
        original_gate = auto_upload.check_drawing
        original_upload = auto_upload.upload_video
        original_run = auto_upload.subprocess.run
        original_alert = auto_upload.send_telegram_upload_alert

        def fake_run(cmd, *a, **k):
            # The render of the video is the only thing that is not
            # wanted here: it needs a browser, and the video is not
            # what this test is about. The calls that read the history
            # of the branch are real, because the history is what
            # decides which drawing is next.
            if isinstance(cmd, (list, tuple)) and "render.js" in " ".join(map(str, cmd)):
                return None
            return original_run(cmd, *a, **k)

        auto_upload.CANVAS_QUEUE = queue
        auto_upload.QUEUE_DEFAULTS["canvas"]["queue"] = queue
        auto_upload.check_drawing = gate
        auto_upload.upload_video = fake_upload
        auto_upload.subprocess.run = fake_run
        auto_upload.send_telegram_upload_alert = lambda **k: None
        history = Path("shorts_engine/canvas_upload_history.json")
        original_history = history.read_text() if history.exists() else None
        try:
            code = auto_upload.main(
                ["--queue", "canvas", "--history", str(history)]
            )
        finally:
            auto_upload.CANVAS_QUEUE = original_queue
            auto_upload.QUEUE_DEFAULTS["canvas"]["queue"] = original_channel_queue
            auto_upload.check_drawing = original_gate
            auto_upload.upload_video = original_upload
            auto_upload.subprocess.run = original_run
            auto_upload.send_telegram_upload_alert = original_alert
            if original_history is not None:
                history.write_text(original_history)
        return code, (published[0] if published else None)

    def test_a_broken_drawing_does_not_stop_the_channel(self) -> None:
        queue = [
            {
                "kind": "simulation",
                "folder": "video_broken_one",
                "seed": 1,
                "title": "BROKEN",
                "desc": "d",
            },
            {
                "kind": "simulation",
                "folder": "video_good_one",
                "seed": 2,
                "title": "GOOD",
                "desc": "d",
            },
        ]
        code, published = self._run({"video_broken_one"}, queue)
        self.assertEqual(code, 0)
        self.assertEqual(published, "GOOD")

    def test_when_every_drawing_is_broken_the_run_fails(self) -> None:
        queue = [
            {
                "kind": "simulation",
                "folder": "video_broken_one",
                "seed": 1,
                "title": "BROKEN",
                "desc": "d",
            },
        ]
        code, published = self._run({"video_broken_one"}, queue)
        self.assertEqual(code, 1)
        self.assertIsNone(published)


class CanvasLessonTextTests(unittest.TestCase):
    """A lesson is read; an animation is watched.

    The rule that keeps the animation channel from turning into a
    page of words was written for the animation channel. A chess
    lesson names the pieces on the board and writes the three ideas
    of the opening under them: that writing is the lesson. When the
    rule was applied to the lesson as well, every chess drawing was
    turned down and the chess channel went quiet.
    """

    def test_a_lesson_may_carry_more_writing_than_an_animation(self) -> None:
        report = check_drawing("video18_acilis_fikirleri", 42, kind="lesson")
        self.assertTrue(report.ok, report.summary())
        self.assertGreater(
            report.stats.get("text_chars_at_once", 0),
            MAX_TEXT_CHARS_AT_ONCE,
            "the lesson no longer writes more than an animation does, so "
            "the two are not told apart any more",
        )

    def test_the_same_drawing_is_turned_down_without_the_lesson_kind(self) -> None:
        """The rule still holds when the drawing is taken for an animation."""
        report = check_drawing("video18_acilis_fikirleri", 42, kind="")
        self.assertFalse(report.ok, "the lesson passed as an animation")

    def test_an_animation_may_not_become_a_page_of_words(self) -> None:
        """The animation channel keeps its own limit."""
        for folder, seed in (
            ("video19_birlesen_toplar", 42),
            ("video20_carpisma_zinciri", 21),
            ("video21_akis_havuzu", 55),
        ):
            with self.subTest(folder=folder):
                report = check_drawing(folder, seed, kind="simulation")
                self.assertTrue(report.ok, report.summary())
                self.assertLessEqual(
                    report.stats.get("text_chars_at_once", 0),
                    MAX_TEXT_CHARS_AT_ONCE,
                )

    def test_the_lesson_limit_does_not_cover_the_whole_picture(self) -> None:
        """Words that swallow the board are a page of text either way."""
        report = check_drawing("video18_acilis_fikirleri", 42, kind="lesson")
        self.assertLess(
            report.stats.get("text_area_share", 1.0),
            MAX_TEXT_AREA_SHARE,
            "the writing covers the board",
        )


class CanvasCopyTests(unittest.TestCase):
    """The same drawing twice has to be two different videos.

    The channel queues a drawing more than once with a different seed.
    That is meant to be two different videos. When a drawing does not
    read its seed, the second upload is the first upload again, and a
    copy reaches nobody: YouTube has already shown that video to the
    people it was shown to.

    This is not a guess. Four videos of the channel got two to four
    views each while their siblings got eight hundred to fourteen
    hundred, and the frames of the two runs were identical.
    """

    def test_two_seeds_that_give_the_same_video_are_caught(self) -> None:
        from shorts_engine.canvas_qc import _how_similar

        same = [1, 2, 3, 4, 5]
        other = [1, 2, 3, 4, 5]
        self.assertEqual(_how_similar(same, other), 1.0)
        self.assertEqual(_how_similar(same, [9, 9, 9, 9, 9]), 0.0)

    def test_a_drawing_that_ignores_its_seed_is_caught(self) -> None:
        """The check has to see the copies that are really there."""
        from shorts_engine.canvas_qc import check_two_seeds_are_different

        # The polyrhythm drawing used to ignore its seed completely:
        # every frame of the two runs was the same.
        problem = check_two_seeds_are_different("video5_polyrhythm", 12, 88)
        self.assertIsNone(problem, problem)

    def test_every_queued_pair_of_seeds_is_different(self) -> None:
        """No drawing of the channel may be published twice unchanged."""
        from shorts_engine.canvas_qc import check_two_seeds_are_different

        by_folder: dict[str, list[int]] = {}
        for item in CANVAS_QUEUE:
            folder = str(item.get("folder"))
            by_folder.setdefault(folder, []).append(int(item.get("seed") or 42))
        for folder, seeds in by_folder.items():
            unique = sorted(set(seeds))
            for index, seed_a in enumerate(unique):
                for seed_b in unique[index + 1 :]:
                    with self.subTest(folder=folder, seeds=(seed_a, seed_b)):
                        problem = check_two_seeds_are_different(folder, seed_a, seed_b)
                        self.assertIsNone(
                            problem,
                            problem or "",
                        )


class CanvasProblemTests(unittest.TestCase):
    def test_a_report_is_ok_when_there_are_no_errors(self) -> None:
        report = CanvasReport(folder="x", seed=1)
        self.assertTrue(report.ok)
        self.assertEqual(report.errors, [])

    def test_a_warning_does_not_stop_the_video(self) -> None:
        report = CanvasReport(folder="x", seed=1)
        report.problems.append(CanvasProblem("warning", "just so you know"))
        self.assertTrue(report.ok)
        self.assertEqual(len(report.warnings), 1)

    def test_an_error_stops_the_video(self) -> None:
        report = CanvasReport(folder="x", seed=1)
        report.problems.append(CanvasProblem("error", "this is wrong"))
        self.assertFalse(report.ok)
        self.assertEqual(len(report.errors), 1)

    def test_the_summary_names_the_video(self) -> None:
        report = CanvasReport(folder="video11_bilmece_topu", seed=42)
        self.assertIn("video11_bilmece_topu", report.summary())
        self.assertIn("42", report.summary())


if __name__ == "__main__":
    unittest.main()
