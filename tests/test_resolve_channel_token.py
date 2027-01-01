"""A channel has to publish even when its token died.

The secret of a channel holds the token that the upload uses. A refresh
token can be revoked at any time, and the upload then fails even though
the channel was re-authorised a moment earlier. The renewed token waits
in the artifact of that run, so the upload fetches it from there and
publishes on.
"""
from __future__ import annotations

import importlib
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]


def _load_module():
    sys.path.insert(0, str(ROOT))
    sys.path.insert(0, str(ROOT / "scripts"))
    try:
        module = importlib.import_module("resolve_channel_token")
    finally:
        sys.path.pop(0)
        sys.path.pop(0)
    return module


class ResolveChannelTokenTests(unittest.TestCase):
    """The token of a channel is found, wherever it lives."""

    def setUp(self) -> None:
        self.module = _load_module()
        # The artifact must not be written to over the network in a test.
        patcher = mock.patch.object(self.module, "extend_retention")
        self.keep = patcher.start()
        self.addCleanup(patcher.stop)
        self._environ = dict(os.environ)
        self._tmp = tempfile.TemporaryDirectory()
        self.cwd = Path(self._tmp.name)
        self._previous = Path.cwd()
        os.chdir(self.cwd)
        self.token_path = self.cwd / "shorts_engine" / "token_canvas.json"
        self.secret = json.dumps({"token": "a", "refresh_token": "b"})

    def tearDown(self) -> None:
        os.chdir(self._previous)
        os.environ.clear()
        os.environ.update(self._environ)
        self._tmp.cleanup()

    def _run(self) -> int:
        return self.module.main(
            [
                "--channel",
                "canvas",
                "--token-path",
                str(self.token_path),
                "--repo",
                "owner/repo",
            ]
        )

    def test_a_working_secret_is_used(self) -> None:
        """A token that refreshes is kept as it is."""
        os.environ["YOUTUBE_TOKEN_CANVAS"] = self.secret
        with mock.patch.object(self.module, "_alive", return_value=True):
            with mock.patch.object(self.module, "newest_artifact") as artifact:
                code = self._run()
        artifact.assert_not_called()
        self.assertEqual(code, 0)
        self.assertEqual(
            json.loads(self.token_path.read_text(encoding="utf-8"))["refresh_token"], "b"
        )

    def test_a_dead_token_is_replaced_by_the_renewed_one(self) -> None:
        """A revoked token is taken from the artifact of an earlier run."""
        os.environ["YOUTUBE_TOKEN_CANVAS"] = self.secret
        renewed = json.dumps({"token": "c", "refresh_token": "d"})

        with mock.patch.object(self.module, "_alive", side_effect=[False, True]):
            with mock.patch.object(
                self.module, "newest_artifact", return_value={"id": 7}
            ) as artifact:
                with mock.patch.object(
                    self.module, "artifact_token", return_value=renewed
                ):
                    code = self._run()

        artifact.assert_called_once_with("owner/repo", "canvas")
        self.assertEqual(code, 0)
        self.assertEqual(
            json.loads(self.token_path.read_text(encoding="utf-8"))["refresh_token"], "d"
        )

    def test_an_empty_secret_is_replaced_by_the_renewed_one(self) -> None:
        """A channel without a token still finds its renewed one."""
        os.environ.pop("YOUTUBE_TOKEN_CANVAS", None)
        renewed = json.dumps({"token": "c", "refresh_token": "d"})

        with mock.patch.object(self.module, "_alive", return_value=True):
            with mock.patch.object(
                self.module, "newest_artifact", return_value={"id": 7}
            ):
                with mock.patch.object(
                    self.module, "artifact_token", return_value=renewed
                ):
                    code = self._run()

        self.assertEqual(code, 0)
        self.assertTrue(self.token_path.exists())

    def test_a_dead_token_without_a_renewal_stops_the_run(self) -> None:
        """Nothing that works is a reason, not a broken upload."""
        os.environ["YOUTUBE_TOKEN_CANVAS"] = self.secret

        with mock.patch.object(self.module, "_alive", side_effect=[False, False]):
            with mock.patch.object(
                self.module, "newest_artifact", return_value={"id": 7}
            ):
                with mock.patch.object(
                    self.module, "artifact_token", return_value=self.secret
                ):
                    with self.assertRaises(SystemExit) as caught:
                        self._run()

        self.assertIn("authorised again", str(caught.exception))

    def test_a_broken_secret_is_not_written(self) -> None:
        """A secret that does not hold JSON is of no use."""
        os.environ["YOUTUBE_TOKEN_CANVAS"] = "not json"
        renewed = json.dumps({"token": "c", "refresh_token": "d"})

        with mock.patch.object(self.module, "_alive", return_value=True):
            with mock.patch.object(
                self.module, "newest_artifact", return_value={"id": 7}
            ):
                with mock.patch.object(
                    self.module, "artifact_token", return_value=renewed
                ):
                    code = self._run()

        self.assertEqual(code, 0)
        self.assertEqual(
            json.loads(self.token_path.read_text(encoding="utf-8"))["refresh_token"], "d"
        )

    def test_an_unknown_channel_is_refused(self) -> None:
        """A channel that does not exist has no secret."""
        with self.assertRaises(SystemExit) as caught:
            self.module._secret_of("nope")
        self.assertIn("Unknown channel", str(caught.exception))

    def test_the_source_of_the_token_is_recorded(self) -> None:
        """The report says where the token of a channel came from."""
        os.environ["YOUTUBE_TOKEN_CANVAS"] = self.secret
        with mock.patch.object(self.module, "_alive", return_value=True):
            self._run()

        sources = json.loads(
            (self.cwd / "shorts_engine" / "channel_token_sources.json").read_text(encoding="utf-8")
        )
        self.assertEqual(sources["canvas"]["source"], "secret")

    def test_a_renewed_token_is_recorded_as_such(self) -> None:
        """A token that came from an artifact is marked as that."""
        os.environ["YOUTUBE_TOKEN_CANVAS"] = self.secret
        renewed = json.dumps({"token": "c", "refresh_token": "d"})

        with mock.patch.object(self.module, "_alive", side_effect=[False, True]):
            with mock.patch.object(
                self.module, "newest_artifact", return_value={"id": 7, "workflow_run": {"id": 42}}
            ):
                with mock.patch.object(
                    self.module, "artifact_token", return_value=renewed
                ):
                    self._run()

        sources = json.loads(
            (self.cwd / "shorts_engine" / "channel_token_sources.json").read_text(encoding="utf-8")
        )
        self.assertEqual(sources["canvas"]["source"], "artifact")
        self.assertIn("42", sources["canvas"]["detail"])

    def test_the_record_holds_no_credential(self) -> None:
        """The record says where the token came from, not what it is."""
        os.environ["YOUTUBE_TOKEN_CANVAS"] = self.secret
        with mock.patch.object(self.module, "_alive", return_value=True):
            self._run()

        text = (self.cwd / "shorts_engine" / "channel_token_sources.json").read_text(
            encoding="utf-8"
        )
        self.assertNotIn("b", text.split('"source": "secret"')[1])
        self.assertNotIn(self.secret, text)


if __name__ == "__main__":
    unittest.main()
