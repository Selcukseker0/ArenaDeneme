"""The previews of every channel can be fetched with one command.

The preview of a channel lives in the artifact of the run that drew
it. The artifact carries the name of the channel, so the run of a
channel is found by looking at the artifacts of the runs.
"""

from __future__ import annotations

import importlib.util
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "fetch_previews.py"
spec = importlib.util.spec_from_file_location("fetch_previews", SCRIPT)
assert spec and spec.loader
fetch_previews = importlib.util.module_from_spec(spec)
spec.loader.exec_module(fetch_previews)


def fake_gh(runs: list[dict], artifacts: dict[int, list[str]]):
    """A gh that answers the two questions the script asks."""
    calls: list[tuple[str, ...]] = []

    def answer(*args: str) -> tuple[int, str]:
        calls.append(args)
        if args[:3] == ("run", "list", "--workflow"):
            return 0, json.dumps(runs)
        if args[0] == "api":
            run_id = int(args[1].split("/actions/runs/")[1].split("/")[0])
            return 0, "\n".join(artifacts.get(run_id, []))
        raise AssertionError(f"unexpected call: {args}")

    answer.calls = calls  # type: ignore[attr-defined]
    return answer


class LatestRunTests(unittest.TestCase):
    """Which run belongs to which channel."""

    def test_the_newest_finished_run_of_a_channel_is_found(self) -> None:
        runs = [
            {"databaseId": 300, "conclusion": "success"},
            {"databaseId": 200, "conclusion": "success"},
            {"databaseId": 100, "conclusion": "failure"},
        ]
        gh = fake_gh(
            runs,
            {300: ["preview-canvas"], 200: ["preview-chess"], 100: ["preview-tr"]},
        )

        with mock.patch.object(fetch_previews, "run_gh", gh):
            found = fetch_previews.latest_runs()

        self.assertEqual(found.get("canvas"), 300)
        self.assertEqual(found.get("chess"), 200)
        self.assertNotIn("tr", found, "a run that failed was used")

    def test_a_run_that_failed_is_not_used(self) -> None:
        gh = fake_gh([{"databaseId": 50, "conclusion": "failure"}], {})

        with mock.patch.object(fetch_previews, "run_gh", gh):
            found = fetch_previews.latest_runs()

        self.assertEqual(found, {})

    def test_a_run_without_a_preview_is_not_used(self) -> None:
        gh = fake_gh([{"databaseId": 7, "conclusion": "success"}], {7: ["something-else"]})

        with mock.patch.object(fetch_previews, "run_gh", gh):
            found = fetch_previews.latest_runs()

        self.assertEqual(found, {})


class DownloadTests(unittest.TestCase):
    """The video ends up in a folder of its own."""

    def test_the_video_is_put_into_its_own_folder(self) -> None:
        calls: list[tuple[str, ...]] = []

        def answer(*args: str) -> tuple[int, str]:
            calls.append(args)
            return 0, ""

        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "previews"

            def answer_with_file(*args: str) -> tuple[int, str]:
                calls.append(args)
                # The download writes the video into the target folder.
                Path(args[args.index("--dir") + 1], "canvas.mp4").write_bytes(b"video")
                return 0, ""

            with mock.patch.object(fetch_previews, "run_gh", answer_with_file):
                ok = fetch_previews.download(1, "canvas", out)

            self.assertTrue(ok)
            self.assertTrue((out / "canvas" / "canvas.mp4").exists())

    def test_the_artifact_name_carries_the_channel(self) -> None:
        """The name of the artifact is how the channel is known."""
        calls: list[tuple[str, ...]] = []

        def answer(*args: str) -> tuple[int, str]:
            calls.append(args)
            return 0, ""

        with mock.patch.object(fetch_previews, "run_gh", answer):
            fetch_previews.download(42, "chess", Path("/tmp/previews-test"))

        self.assertIn("preview-chess", calls[0])
        self.assertIn("42", calls[0])


if __name__ == "__main__":
    unittest.main()
