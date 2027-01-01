"""The published video has to be seen by anybody.

The upload answers with a video id and nothing more. The question that
matters afterwards is whether the video really reached the channel and
is really public, and that question is answered by asking YouTube the
way a viewer would ask. The check is done on the public side, so it
needs no token and no scope, and it works for the channels that are
set up with the upload scope alone.
"""

from __future__ import annotations

import json
import unittest
import urllib.error
from pathlib import Path
from unittest import mock

from scripts.check_public_video import check, fetch_oembed

REPO_ROOT = Path(__file__).resolve().parent.parent


class CheckPublicVideoTests(unittest.TestCase):
    """The check itself."""

    def test_a_public_video_passes(self) -> None:
        body = json.dumps(
            {
                "title": "Küçük Toplar Birleşip Büyüyor! #shorts",
                "author_name": "CanvasVideos",
                "author_url": "https://www.youtube.com/channel/xyz",
            }
        ).encode("utf-8")

        class FakeResponse:
            def __init__(self, payload: bytes) -> None:
                self._payload = payload

            def read(self) -> bytes:
                return self._payload

            def __enter__(self) -> "FakeResponse":
                return self

            def __exit__(self, *args: object) -> None:
                return None

        with mock.patch(
            "urllib.request.urlopen", return_value=FakeResponse(body)
        ):
            problems = check("abc123")
        self.assertEqual(problems, [])

    def test_a_private_video_is_caught(self) -> None:
        error = urllib.error.HTTPError(
            url="https://www.youtube.com/oembed",
            code=404,
            msg="Not Found",
            hdrs=None,
            fp=None,
        )
        with mock.patch("urllib.request.urlopen", side_effect=error):
            problems = check("abc123")
        self.assertEqual(len(problems), 1)
        self.assertIn("not visible to the public", problems[0])

    def test_a_video_published_under_the_wrong_title_is_caught(self) -> None:
        body = json.dumps({"title": "Baska bir baslik", "author_name": "X"}).encode(
            "utf-8"
        )

        class FakeResponse:
            def read(self) -> bytes:
                return body

            def __enter__(self) -> "FakeResponse":
                return self

            def __exit__(self, *args: object) -> None:
                return None

        with mock.patch("urllib.request.urlopen", return_value=FakeResponse()):
            problems = check("abc123", "Dogru baslik")
        self.assertEqual(len(problems), 1)
        self.assertIn("Baska bir baslik", problems[0])

    def test_a_network_failure_is_reported_rather_than_hidden(self) -> None:
        with mock.patch(
            "urllib.request.urlopen", side_effect=urllib.error.URLError("no route")
        ):
            problems = check("abc123")
        self.assertEqual(len(problems), 1)
        self.assertIn("could not be checked", problems[0])

    def test_the_url_asks_about_the_video_that_was_given(self) -> None:
        seen: dict[str, str] = {}

        class FakeResponse:
            def read(self) -> bytes:
                return b"{}"

            def __enter__(self) -> "FakeResponse":
                return self

            def __exit__(self, *args: object) -> None:
                return None

        def fake_urlopen(request, timeout=None):
            seen["url"] = request.full_url
            return FakeResponse()

        with mock.patch("urllib.request.urlopen", fake_urlopen):
            fetch_oembed("zyxwvu")
        self.assertIn("watch%3Fv%3Dzyxwvu", seen["url"])


class CanvasWorkflowChecksThePublicVideoTests(unittest.TestCase):
    """Every channel has to run the check after the upload."""

    WORKFLOWS = {
        "daily_canvas_shorts.yml": "shorts_engine/canvas_upload_history.json",
        "daily_chess_shorts.yml": "shorts_engine/chess_upload_history.json",
        "daily_data_shorts.yml": "shorts_engine/data_upload_history.json",
        "daily_chat_stories.yml": "shorts_engine/chat_upload_history.json",
        "daily_shorts.yml": "shorts_engine/upload_history.json",
    }

    def setUp(self) -> None:
        self.workflows = {
            name: (
                REPO_ROOT / ".github" / "workflows" / name
            ).read_text(encoding="utf-8")
            for name in self.WORKFLOWS
        }

    def test_every_channel_checks_the_published_video(self) -> None:
        for name, text in self.workflows.items():
            with self.subTest(workflow=name):
                self.assertIn("Check the published video can be seen", text)
                self.assertIn("scripts/check_published_video.py", text)

    def test_every_channel_checks_its_own_history(self) -> None:
        for name, history in self.WORKFLOWS.items():
            with self.subTest(workflow=name):
                self.assertIn(history, self.workflows[name])

    def test_the_check_runs_after_the_upload(self) -> None:
        for name, text in self.workflows.items():
            with self.subTest(workflow=name):
                upload = text.index("name: Render")
                check = text.index("Check the published video can be seen")
                self.assertLess(upload, check)


class NewestVideoTests(unittest.TestCase):
    """The check has to find the video the last run published."""

    def setUp(self) -> None:
        import tempfile

        self.tmp = tempfile.TemporaryDirectory()
        self.history = Path(self.tmp.name) / "history.json"

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def _write(self, entries: list) -> None:
        self.history.write_text(json.dumps(entries), encoding="utf-8")

    def test_the_newest_video_is_found(self) -> None:
        self._write(
            [
                {"folder": "a", "video_id": "first"},
                {"folder": "b", "video_id": "second"},
            ]
        )
        from scripts.check_published_video import newest_video

        self.assertEqual(newest_video(self.history), ("second", None))

    def test_the_title_is_used_when_the_history_carries_one(self) -> None:
        self._write([{"key": "k", "video_id": "abc", "title": "Bir baslik"}])
        from scripts.check_published_video import newest_video

        self.assertEqual(newest_video(self.history), ("abc", "Bir baslik"))

    def test_an_entry_without_a_video_is_skipped(self) -> None:
        self._write(
            [
                {"folder": "a", "video_id": "real"},
                {"folder": "b", "video_id": ""},
                {"folder": "c", "video_id": "-"},
            ]
        )
        from scripts.check_published_video import newest_video

        self.assertEqual(newest_video(self.history), ("real", None))

    def test_a_missing_history_is_not_a_crash(self) -> None:
        from scripts.check_published_video import newest_video

        self.assertEqual(newest_video(self.history), ("", None))


class PerformanceReportExplainsItsScopeTests(unittest.TestCase):
    """The performance report has to say why it cannot run.

    Two channels are set up with the upload scope alone, on purpose.
    Measuring a channel means reading the list of its videos, and that
    needs the manage scope, so the tool cannot run for them. The error
    has to say that, rather than leaving a bare "missing scope" that
    looks like a broken token.
    """

    def test_the_message_points_at_the_public_check(self) -> None:
        import logging
        import tempfile

        from shorts_engine import video_performance

        token = {
            "scopes": ["https://www.googleapis.com/auth/youtube.upload"],
            "refresh_token": "x",
            "client_id": "y",
            "client_secret": "z",
        }
        with tempfile.TemporaryDirectory() as tmp:
            token_path = Path(tmp) / "token.json"
            token_path.write_text(json.dumps(token), encoding="utf-8")
            with self.assertLogs(level=logging.ERROR) as captured:
                code = video_performance.main(
                    [
                        "--channel",
                        "canvas",
                        "--token-path",
                        str(token_path),
                        "--report",
                        str(Path(tmp) / "report.json"),
                    ]
                )
        self.assertEqual(code, 1)
        joined = "\n".join(captured.output)
        self.assertIn("manage scope", joined)
        self.assertIn("check_public_video.py", joined)


if __name__ == "__main__":
    unittest.main()
