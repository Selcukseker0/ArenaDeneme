"""The token report has to say where the token of a channel came from.

A channel whose secret is dead can still publish with the token of an
earlier authorisation run. The report has to name that source, otherwise
a secret that needs to be written anew looks healthy.
"""
from __future__ import annotations

import importlib
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _load_module():
    sys.path.insert(0, str(ROOT / "scripts"))
    try:
        module = importlib.import_module("check_tokens")
    finally:
        sys.path.pop(0)
    return module


class TokenSourceTests(unittest.TestCase):
    """The source of the token reaches the report."""

    def setUp(self) -> None:
        self.module = _load_module()
        self._tmp = tempfile.TemporaryDirectory()
        self.cwd = Path(self._tmp.name)
        self._previous = Path.cwd()
        os.chdir(self.cwd)

    def tearDown(self) -> None:
        os.chdir(self._previous)
        self._tmp.cleanup()

    def test_a_channel_without_a_record_has_no_source(self) -> None:
        """Nothing is said about a source that was never written down."""
        self.assertEqual(self.module._token_sources(), {})

    def test_the_source_of_a_channel_is_read(self) -> None:
        """The record of the source is read as it was written."""
        path = Path("shorts_engine/channel_token_sources.json")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            json.dumps(
                {
                    "canvas": {"source": "artifact", "detail": "the secret is dead"},
                    "chess": {"source": "secret"},
                }
            ),
            encoding="utf-8",
        )

        sources = self.module._token_sources()
        self.assertEqual(sources["canvas"]["source"], "artifact")
        self.assertEqual(sources["chess"]["source"], "secret")

    def test_a_broken_record_is_ignored(self) -> None:
        """A record that cannot be read does not break the check."""
        path = Path("shorts_engine/channel_token_sources.json")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("not json", encoding="utf-8")
        self.assertEqual(self.module._token_sources(), {})

    def test_the_report_names_the_source(self) -> None:
        """The record of a channel carries its source."""
        path = Path("shorts_engine/channel_token_sources.json")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            json.dumps({"canvas": {"source": "artifact", "detail": "from run 42"}}),
            encoding="utf-8",
        )

        token = Path("shorts_engine/token_canvas.json")
        token.parent.mkdir(parents=True, exist_ok=True)
        token.write_text("not json", encoding="utf-8")

        record = self.module.check_channel("canvas", token)
        self.assertEqual(record["token_source"], "artifact")
        self.assertEqual(record["token_source_detail"], "from run 42")


if __name__ == "__main__":
    unittest.main()
