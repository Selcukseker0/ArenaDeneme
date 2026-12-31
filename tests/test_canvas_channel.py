"""What the Canvas channel is allowed to publish.

The Canvas channel is the animation channel. It carries physics toys,
puzzles and satisfying loops. A narrated video is a different kind of
video, and putting one on that channel breaks what the channel is:
a viewer who opens it for a simulation finds a story instead.

The kind is written down in every queue entry, so the mistake is caught
before the upload and not by a viewer.
"""

from __future__ import annotations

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

CANVAS_ROOT = Path("canvas_shorts")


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
            with self.subTest(folder=item.get("folder")):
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

    def test_a_mislabelled_story_is_still_skipped(self) -> None:
        """The label can lie; the drawing cannot.

        This is the mistake that reached the channel: a narrated piece
        that looked like an animation to whoever queued it.
        """
        import shorts_engine.auto_canvas_upload as auto_upload

        original = auto_upload.CANVAS_QUEUE
        auto_upload.CANVAS_QUEUE = [
            # Declared as a simulation, but it is a story.
            {"kind": "simulation", "folder": "video9_vector_story", "seed": 77},
            {"kind": "simulation", "folder": "video8_falling_sand", "seed": 55},
        ]
        try:
            chosen = pick_next([])
        finally:
            auto_upload.CANVAS_QUEUE = original
        self.assertIsNotNone(chosen)
        self.assertEqual(
            chosen["folder"],
            "video8_falling_sand",
            "a story must not reach the channel just because it is labelled well",
        )

    def test_a_mislabelled_story_alone_picks_nothing(self) -> None:
        import shorts_engine.auto_canvas_upload as auto_upload

        original = auto_upload.CANVAS_QUEUE
        auto_upload.CANVAS_QUEUE = [
            {"kind": "simulation", "folder": "video9_vector_story", "seed": 77},
        ]
        try:
            chosen = pick_next([])
        finally:
            auto_upload.CANVAS_QUEUE = original
        self.assertIsNone(chosen)

    def test_the_story_drawing_is_recognised_as_narrated(self) -> None:
        found = narrative_tokens_found("video9_vector_story")
        self.assertTrue(found, "the narrated drawing must be recognisable")
        self.assertIn("SCENES", found)

    def test_an_animation_drawing_has_no_narrative_tokens(self) -> None:
        self.assertEqual(narrative_tokens_found("video8_falling_sand"), [])
        self.assertEqual(narrative_tokens_found("video11_bilmece_topu"), [])


if __name__ == "__main__":
    unittest.main()
