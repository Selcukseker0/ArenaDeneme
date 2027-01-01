"""The push of the history must not lose a record.

Two runs of the same channel can finish at the same time. Both add a
record to the same JSON list and both try to push. The second one
finds the branch already moved, and the way the push was done before
dropped the other run's record — the video it published was uploaded
again on the next run.

These tests drive the real script against real git repositories, so
they show what happens when two runs meet at the same branch.
"""
from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "push_history.py"


def _git(*args: str, cwd: Path) -> subprocess.CompletedProcess[str]:
    result = subprocess.run(
        ["git", *args], cwd=cwd, capture_output=True, text=True
    )
    if result.returncode != 0:
        raise AssertionError(f"git {args} failed: {result.stdout}{result.stderr}")
    return result


class ConcurrentPushTests(unittest.TestCase):
    """Two runs at the same time must both leave their record behind."""

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)
        self.remote = self.tmp / "remote.git"
        _git("init", "-q", "--bare", "-b", "main", str(self.remote), cwd=self.tmp)

        seed = self.tmp / "seed"
        seed.mkdir()
        _git("init", "-q", "-b", "main", cwd=seed)
        _git("config", "user.email", "t@t.t", cwd=seed)
        _git("config", "user.name", "t", cwd=seed)
        (seed / "history.json").write_text("[]\n", encoding="utf-8")
        (seed / "scripts").mkdir()
        (seed / "scripts" / "push_history.py").write_bytes(SCRIPT.read_bytes())
        # The script reads the record rules from the package.
        (seed / "shorts_engine" / "services").mkdir(parents=True)
        (seed / "shorts_engine" / "__init__.py").write_text(
            (ROOT / "shorts_engine" / "__init__.py").read_text(encoding="utf-8"),
            encoding="utf-8",
        )
        (seed / "shorts_engine" / "services" / "__init__.py").write_text(
            (ROOT / "shorts_engine" / "services" / "__init__.py").read_text(
                encoding="utf-8"
            ),
            encoding="utf-8",
        )
        (seed / "shorts_engine" / "services" / "history_records.py").write_bytes(
            (
                ROOT / "shorts_engine" / "services" / "history_records.py"
            ).read_bytes()
        )
        _git("add", "-A", cwd=seed)
        _git("commit", "-q", "-m", "init", cwd=seed)
        _git("remote", "add", "origin", str(self.remote), cwd=seed)
        _git("push", "-q", "-u", "origin", "main", cwd=seed)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def _clone(self, name: str) -> Path:
        work = self.tmp / name
        _git("clone", "-q", str(self.remote), str(work), cwd=self.tmp)
        _git("config", "user.email", "t@t.t", cwd=work)
        _git("config", "user.name", "t", cwd=work)
        return work

    def _push(self, work: Path) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [
                sys.executable,
                "scripts/push_history.py",
                "--message",
                "Update history [skip ci]",
                "--file",
                "history.json",
            ],
            cwd=work,
            capture_output=True,
            text=True,
        )

    def _remote_records(self) -> list[dict]:
        raw = _git("show", "main:history.json", cwd=self.remote).stdout
        return json.loads(raw)

    def test_two_runs_at_the_same_time_keep_both_records(self) -> None:
        first = self._clone("first")
        second = self._clone("second")
        (first / "history.json").write_text(
            json.dumps([{"key": "first"}], indent=2) + "\n", encoding="utf-8"
        )
        (second / "history.json").write_text(
            json.dumps([{"key": "second"}], indent=2) + "\n", encoding="utf-8"
        )

        self._push(first)
        self._push(second)

        keys = sorted(record["key"] for record in self._remote_records())
        self.assertEqual(keys, ["first", "second"])

    def test_three_runs_at_the_same_time_keep_every_record(self) -> None:
        works = [self._clone(f"work{index}") for index in range(3)]
        for index, work in enumerate(works):
            (work / "history.json").write_text(
                json.dumps([{"key": f"key{index}"}], indent=2) + "\n",
                encoding="utf-8",
            )
        for work in works:
            self._push(work)

        keys = sorted(record["key"] for record in self._remote_records())
        self.assertEqual(keys, ["key0", "key1", "key2"])

    def test_the_same_record_is_written_once(self) -> None:
        work = self._clone("work")
        (work / "history.json").write_text(
            json.dumps([{"key": "same"}, {"key": "same"}], indent=2) + "\n",
            encoding="utf-8",
        )
        self._push(work)

        records = self._remote_records()
        self.assertEqual([record["key"] for record in records], ["same"])

    def test_two_runs_that_write_the_same_record_keep_one(self) -> None:
        first = self._clone("first")
        second = self._clone("second")
        record = json.dumps([{"key": "same", "video_id": "zz"}], indent=2) + "\n"
        (first / "history.json").write_text(record, encoding="utf-8")
        (second / "history.json").write_text(record, encoding="utf-8")

        self._push(first)
        self._push(second)

        records = self._remote_records()
        self.assertEqual(len(records), 1)

    def test_a_run_with_nothing_to_change_succeeds(self) -> None:
        work = self._clone("work")
        result = self._push(work)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_every_push_of_a_series_keeps_the_earlier_records(self) -> None:
        """A run adds its record to the history it finds, not over it."""
        for index in range(4):
            work = self._clone(f"work{index}")
            records = json.loads(
                (work / "history.json").read_text(encoding="utf-8")
            )
            records.append({"key": f"key{index}"})
            (work / "history.json").write_text(
                json.dumps(records, indent=2) + "\n", encoding="utf-8"
            )
            self._push(work)
            records = self._remote_records()
            self.assertEqual(len(records), index + 1, records)


if __name__ == "__main__":
    unittest.main()
