"""Two runs of the same channel must not publish the same video.

A run that starts while another one is still working reads the history
of the branch as well. What the other run has already reserved is
there, so the item it picked is not picked again.

The records of the branch are only used to *choose*. They are not
written into the local file, because that file is the one that gets
pushed: a reservation that belongs to another run must not be dropped
by this one.
"""
from __future__ import annotations

import json
import subprocess
import tempfile
import unittest
from pathlib import Path

from shorts_engine.services.history_records import (
    load_remote_records,
    merge_grouped_with_remote,
    merge_records,
    merge_with_remote,
    record_key,
)
from shorts_engine.services.upload_guard import is_done

ROOT = Path(__file__).resolve().parents[1]


def _git(*args: str, cwd: Path) -> subprocess.CompletedProcess[str]:
    result = subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True)
    if result.returncode != 0:
        raise AssertionError(f"git {args} failed: {result.stdout}{result.stderr}")
    return result


class MergeTests(unittest.TestCase):
    """The rules that decide which record counts as which."""

    def test_a_record_is_recognised_by_its_key(self) -> None:
        self.assertEqual(record_key({"key": "a"}), ("key", "a"))
        self.assertEqual(
            record_key({"folder": "video1", "seed": 42}),
            ("folder", "video1", "42"),
        )
        self.assertEqual(
            record_key({"episode": "part1.json"}), ("episode", "part1.json")
        )

    def test_a_record_without_a_key_has_none(self) -> None:
        self.assertIsNone(record_key("just a string"))
        self.assertIsNone(record_key({"note": "free form"}))

    def test_a_record_of_the_branch_is_kept(self) -> None:
        merged = merge_records([{"key": "b"}], [{"key": "a"}])
        self.assertEqual([r["key"] for r in merged], ["a", "b"])

    def test_the_same_record_is_written_once(self) -> None:
        merged = merge_records([{"key": "a"}], [{"key": "a"}])
        self.assertEqual(len(merged), 1)

    def test_the_local_record_wins(self) -> None:
        merged = merge_records(
            [{"key": "a", "state": "uploaded"}], [{"key": "a", "state": "planned"}]
        )
        self.assertEqual(len(merged), 1)
        self.assertEqual(merged[0]["state"], "uploaded")

    def test_a_file_that_is_not_a_list_is_taken_as_it_is(self) -> None:
        mine = {"channels": []}
        self.assertEqual(merge_records(mine, {"channels": [1]}), mine)


class RemoteHistoryTests(unittest.TestCase):
    """What the branch carries is read as it is."""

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
        _git("add", "-A", cwd=seed)
        _git("commit", "-q", "-m", "init", cwd=seed)
        _git("remote", "add", "origin", str(self.remote), cwd=seed)
        _git("push", "-q", "-u", "origin", "main", cwd=seed)

        # The second run of a channel starts before the first one pushes:
        # its local history is empty and it has to read the branch.
        self.other = self._clone("other")

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def _clone(self, name: str) -> Path:
        work = self.tmp / name
        _git("clone", "-q", str(self.remote), str(work), cwd=self.tmp)
        _git("config", "user.email", "t@t.t", cwd=work)
        _git("config", "user.name", "t", cwd=work)
        return work

    def test_the_records_of_the_branch_are_read(self) -> None:
        work = self._clone("work")
        (work / "history.json").write_text(
            json.dumps([{"key": "video1", "state": "planned"}]), encoding="utf-8"
        )
        _git("add", "-A", cwd=work)
        _git("commit", "-q", "-m", "reserve", cwd=work)
        _git("push", "-q", "origin", "main", cwd=work)

        other = self.other
        records = load_remote_records("history.json", cwd=other)
        self.assertEqual([r["key"] for r in records], ["video1"])

    def test_a_branch_that_cannot_be_read_leaves_the_local_list_alone(self) -> None:
        work = self._clone("work")
        records = load_remote_records("does_not_exist.json")
        self.assertEqual(records, [])

    def test_a_reservation_of_another_run_keeps_the_item_out_of_the_queue(
        self,
    ) -> None:
        """The heart of it: the second run must not pick the same item."""
        other = self.other
        work = self._clone("work")
        (work / "history.json").write_text(
            json.dumps([{"key": "video1", "state": "planned"}]), encoding="utf-8"
        )
        _git("add", "-A", cwd=work)
        _git("commit", "-q", "-m", "reserve", cwd=work)
        _git("push", "-q", "origin", "main", cwd=work)

        local = json.loads((other / "history.json").read_text(encoding="utf-8"))
        self.assertEqual(local, [])

        known = merge_with_remote(local, "history.json", cwd=other)
        self.assertTrue(is_done(known, "video1"), "the reservation was not seen")

    def test_the_records_of_the_branch_are_not_written_into_the_file(
        self,
    ) -> None:
        work = self._clone("work")
        (work / "history.json").write_text(
            json.dumps([{"key": "video1", "state": "planned"}]), encoding="utf-8"
        )
        _git("add", "-A", cwd=work)
        _git("commit", "-q", "-m", "reserve", cwd=work)
        _git("push", "-q", "origin", "main", cwd=work)

        other = self.other
        local = json.loads((other / "history.json").read_text(encoding="utf-8"))
        known = merge_with_remote(local, "history.json", cwd=other)
        self.assertEqual(len(known), 1)
        # The local list stays empty: it is the file that gets pushed.
        self.assertEqual(local, [])

    def test_a_history_grouped_by_channel_is_merged_as_well(self) -> None:
        other = self.other
        work = self._clone("work")
        (work / "history.json").write_text(
            json.dumps({"tr": [{"key": "pack1", "channel": "tr"}]}),
            encoding="utf-8",
        )
        _git("add", "-A", cwd=work)
        _git("commit", "-q", "-m", "reserve", cwd=work)
        _git("push", "-q", "origin", "main", cwd=work)

        merged = merge_grouped_with_remote({}, "history.json", cwd=other)
        self.assertEqual(len(merged.get("tr", [])), 1)


if __name__ == "__main__":
    unittest.main()
