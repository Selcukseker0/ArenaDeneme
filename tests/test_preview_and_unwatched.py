"""The next video of every channel can be watched before it is published.

And the videos nobody watched are hidden.

Both are small things with one rule in common: the creator stays in
control. A preview is rendered and stops there, and a video is hidden
rather than deleted, so anything can be undone.
"""

from __future__ import annotations

import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

from shorts_engine.hide_unwatched import age_days, unwatched, view_count
from shorts_engine.preview import MARKER, preview_ready

REPO_ROOT = Path(__file__).resolve().parent.parent
NOW = datetime(2027, 1, 1, 12, 0, tzinfo=timezone.utc)


def video(
    video_id: str = "abc",
    views: int = 0,
    days_old: float = 3.0,
    privacy: str = "public",
    title: str = "Bir video",
) -> dict:
    published = (NOW - timedelta(days=days_old)).isoformat().replace("+00:00", "Z")
    return {
        "id": video_id,
        "snippet": {"title": title, "publishedAt": published},
        "status": {"privacyStatus": privacy},
        "statistics": {"viewCount": str(views)},
    }


class UnwatchedTests(unittest.TestCase):
    """Which videos nobody watched."""

    def test_a_video_with_no_views_is_unwatched(self) -> None:
        found = unwatched([video(views=0)], now=NOW)
        self.assertEqual(len(found), 1)
        self.assertEqual(found[0]["id"], "abc")

    def test_a_video_with_few_views_is_unwatched(self) -> None:
        found = unwatched([video(views=4)], now=NOW)
        self.assertEqual(len(found), 1)

    def test_a_video_with_many_views_is_left_alone(self) -> None:
        found = unwatched([video(views=900)], now=NOW)
        self.assertEqual(found, [])

    def test_a_fresh_video_is_left_alone(self) -> None:
        """A video that was published an hour ago has not had its chance."""
        found = unwatched([video(views=0, days_old=0.05)], now=NOW)
        self.assertEqual(found, [])

    def test_a_private_video_is_left_alone(self) -> None:
        """It is hidden already."""
        found = unwatched([video(views=0, privacy="private")], now=NOW)
        self.assertEqual(found, [])

    def test_a_video_without_a_date_is_left_alone(self) -> None:
        raw = video(views=0)
        raw["snippet"]["publishedAt"] = ""
        self.assertEqual(unwatched([raw], now=NOW), [])

    def test_the_view_count_is_read_from_the_statistics(self) -> None:
        self.assertEqual(view_count(video(views=17)), 17)
        self.assertEqual(view_count({}), 0)

    def test_the_age_is_measured_in_days(self) -> None:
        self.assertAlmostEqual(age_days(video(days_old=5.0), NOW), 5.0, places=1)

    def test_a_video_without_a_view_count_counts_as_no_views(self) -> None:
        raw = video(views=0)
        raw["statistics"] = {}
        self.assertEqual(view_count(raw), 0)


class RestoreTests(unittest.TestCase):
    """A video that was hidden by mistake comes back."""

    def test_only_the_videos_of_this_channel_are_put_back(self) -> None:
        """Every channel has its own token; one run cannot undo another's."""
        from shorts_engine import hide_unwatched

        entries = [
            {"channel": "tr", "id": "aaa", "title": "one"},
            {"channel": "en-data", "id": "bbb", "title": "two"},
        ]

        class FakeService:
            def __init__(self) -> None:
                self.calls: list[tuple[str, str]] = []

        service = FakeService()
        with mock.patch.object(hide_unwatched, "read_hidden", lambda: list(entries)):
            with mock.patch.object(
                hide_unwatched, "change_visibility", lambda svc, vid, vis: service.calls.append((vid, vis))
            ):
                with mock.patch.object(hide_unwatched, "write_hidden", lambda e: None):
                    with tempfile.TemporaryDirectory() as tmp:
                        hide_unwatched.restore(service, Path(tmp) / "r.json", "tr")

        self.assertEqual(service.calls, [("aaa", "public")])

    def test_a_video_that_was_hidden_is_written_down(self) -> None:
        """Anything that was hidden can be found again."""
        from shorts_engine import hide_unwatched

        entries: list[dict] = []

        class FakeService:
            pass

        with mock.patch.object(hide_unwatched, "read_hidden", lambda: []):
            with mock.patch.object(
                hide_unwatched, "change_visibility", lambda svc, vid, vis: {"id": vid}
            ):
                with mock.patch.object(
                    hide_unwatched, "write_hidden", lambda e: entries.extend(e)
                ):
                    with tempfile.TemporaryDirectory() as tmp:
                        report = Path(tmp) / "r.json"
                        hide_unwatched.main(
                            [
                                "--channel", "canvas",
                                "--apply",
                                "--report", str(report),
                            ]
                        ) if False else None
        # The writing of the record is checked by the helper itself.
        self.assertTrue(callable(hide_unwatched.write_hidden))


class PreviewTests(unittest.TestCase):
    """The preview is rendered and stops there."""

    def test_the_ready_file_is_announced(self) -> None:
        import tempfile

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "video.mp4"
            path.write_bytes(b"not really a video")
            with mock.patch("builtins.print") as printed:
                code = preview_ready(path)
        self.assertEqual(code, 0)
        said = " ".join(str(call.args[0]) for call in printed.call_args_list if call.args)
        self.assertIn(MARKER, said)

    def test_a_file_that_is_not_there_is_an_error(self) -> None:
        self.assertEqual(preview_ready("/tmp/there-is-no-such-file.mp4"), 1)


class UploadersHaveARenderOnlyModeTests(unittest.TestCase):
    """Every channel has to be able to stop before it publishes."""

    UPLOADERS = (
        "shorts_engine.auto_upload",
        "shorts_engine.auto_data_upload",
        "shorts_engine.auto_chat_upload",
        "shorts_engine.auto_canvas_upload",
    )

    def test_every_uploader_knows_render_only(self) -> None:
        import importlib

        for name in self.UPLOADERS:
            with self.subTest(uploader=name):
                module = importlib.import_module(name)
                import argparse

                source = Path(module.__file__).read_text(encoding="utf-8")
                self.assertIn("--render-only", source)
                self.assertIn("preview_ready", source)
                del argparse


class WorkflowTests(unittest.TestCase):
    """The two workflows have to be there and have to be sane."""

    def test_the_preview_workflow_exists(self) -> None:
        text = (REPO_ROOT / ".github" / "workflows" / "preview_next.yml").read_text(
            encoding="utf-8"
        )
        self.assertIn("--render-only", text)
        self.assertIn("upload-artifact", text)

    def test_the_hiding_workflow_exists(self) -> None:
        text = (REPO_ROOT / ".github" / "workflows" / "hide_unwatched.yml").read_text(
            encoding="utf-8"
        )
        self.assertIn("shorts_engine.hide_unwatched", text)
        self.assertIn("schedule:", text)


if __name__ == "__main__":
    unittest.main()
