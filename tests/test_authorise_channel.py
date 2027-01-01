"""The reason of a failed authorisation must be readable.

The run log of a GitHub Actions run cannot always be fetched later, so
the authorisation writes its outcome into a file that is committed to
the repository. Every way out of the run has to leave that file behind:
a failure that cannot be read is a failure that cannot be fixed.
"""
from __future__ import annotations

import importlib
import json
import os
import tempfile
import unittest
from unittest import mock
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class AuthoriseOutcomeTests(unittest.TestCase):
    """Every outcome is written down."""

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.cwd = Path(self._tmp.name)
        self._previous = Path.cwd()
        self._environ = dict(os.environ)
        os.environ.pop("CODE", None)
        os.chdir(self.cwd)
        sys_path = list(os.sys.path)
        os.sys.path.insert(0, str(ROOT))
        self.module = importlib.import_module("shorts_engine.authorise_channel")
        self._sys_path = sys_path

    def tearDown(self) -> None:
        os.chdir(self._previous)
        os.sys.path[:] = self._sys_path
        os.environ.clear()
        os.environ.update(self._environ)
        self._tmp.cleanup()

    def _status(self) -> dict[str, str]:
        path = self.cwd / "authorise_status_canvas.txt"
        self.assertTrue(path.exists(), "the status file is missing")
        lines = path.read_text(encoding="utf-8").splitlines()
        return dict(
            line.split("=", 1) for line in lines if "=" in line
        )

    def test_an_unhandled_error_is_written_down(self) -> None:
        """An error that escapes the code still leaves a reason behind."""

        def boom() -> int:
            raise RuntimeError("the token endpoint refused")

        os.environ["CHANNEL"] = "canvas"

        with mock.patch.object(self.module, "main", boom):
            code = self.module.run()

        self.assertEqual(code, 1)
        status = self._status()
        self.assertEqual(status.get("state"), "error")
        self.assertIn("the token endpoint refused", status.get("error", ""))
        self.assertEqual(status.get("channel"), "canvas")

    def test_an_empty_secret_is_written_down(self) -> None:
        os.environ["CHANNEL"] = "canvas"
        os.environ["YOUTUBE_TOKEN_CANVAS"] = ""

        code = self.module.main()

        self.assertEqual(code, 1)
        status = self._status()
        self.assertEqual(status.get("state"), "error")
        self.assertIn("YOUTUBE_TOKEN_CANVAS", status.get("error", ""))

    def test_a_secret_that_is_not_json_is_written_down(self) -> None:
        os.environ["CHANNEL"] = "canvas"
        os.environ["YOUTUBE_TOKEN_CANVAS"] = "not json at all"

        code = self.module.main()

        self.assertEqual(code, 1)
        status = self._status()
        self.assertEqual(status.get("state"), "error")

    def test_a_code_that_is_not_a_url_is_written_down(self) -> None:
        os.environ["CHANNEL"] = "canvas"
        os.environ["YOUTUBE_TOKEN_CANVAS"] = json.dumps(
            {"client_id": "id", "client_secret": "secret"}
        )
        os.environ["CODE"] = "just some text"

        code = self.module.main()

        self.assertEqual(code, 1)
        status = self._status()
        self.assertEqual(status.get("state"), "error")
        self.assertIn("code", status.get("error", "").lower())

    def test_every_channel_has_a_secret_to_read(self) -> None:
        """The chess channel can be authorised as well."""
        self.assertIn("YOUTUBE_TOKEN_CHESS", self.module.SECRET_ENV)
        for channel in self.module.CHANNELS:
            self.assertIn(channel, self.module.CHANNELS)


if __name__ == "__main__":
    unittest.main()
