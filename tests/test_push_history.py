"""The upload history must never lose a record.

Two runs of the same channel can finish at the same time. Both add a
record to the same JSON list and both try to push. The second one finds
the branch already moved, and the way the push was done before dropped
the other run's record — the video it published was uploaded again on
the next run.

These tests cover the merge that replaces that push.
"""
from __future__ import annotations

import importlib.util
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WORKFLOWS = sorted((ROOT / ".github" / "workflows").glob("*.yml"))


def _load_script():
    spec = importlib.util.spec_from_file_location(
        "push_history", ROOT / "scripts" / "push_history.py"
    )
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


class MergeRecordsTests(unittest.TestCase):
    """No record is lost and none is written twice."""

    def setUp(self) -> None:
        self.module = _load_script()

    def test_a_record_from_main_is_kept(self) -> None:
        theirs = [{"key": "a", "state": "uploaded"}]
        mine = [{"key": "b", "state": "uploaded"}]
        merged = self.module.merge_records(mine, theirs)
        self.assertEqual([r["key"] for r in merged], ["a", "b"])

    def test_the_same_record_is_written_once(self) -> None:
        record = {"key": "a", "state": "uploaded"}
        merged = self.module.merge_records([record], [record])
        self.assertEqual(len(merged), 1)

    def test_the_local_record_wins(self) -> None:
        theirs = [{"key": "a", "state": "planned"}]
        mine = [{"key": "a", "state": "uploaded"}]
        merged = self.module.merge_records(mine, theirs)
        self.assertEqual(len(merged), 1)
        self.assertEqual(merged[0]["state"], "uploaded")

    def test_a_record_without_a_key_is_kept(self) -> None:
        theirs = [{"note": "free form"}]
        mine = [{"note": "another"}]
        merged = self.module.merge_records(mine, theirs)
        self.assertEqual(len(merged), 2)

    def test_a_file_that_is_not_a_list_is_taken_as_it_is(self) -> None:
        mine = {"channels": []}
        self.assertEqual(self.module.merge_records(mine, {"channels": [1]}), mine)

    def test_the_folder_and_seed_identify_a_record(self) -> None:
        theirs = [{"folder": "v1", "seed": 42}]
        mine = [{"folder": "v1", "seed": 42}]
        merged = self.module.merge_records(mine, theirs)
        self.assertEqual(len(merged), 1)


class WorkflowPushTests(unittest.TestCase):
    """The workflows push the history the way that keeps the records."""

    def test_every_workflow_that_pushes_a_history_uses_the_script(self) -> None:
        for wf in WORKFLOWS:
            text = wf.read_text(encoding="utf-8")
            if "git rebase origin/main" in text:
                self.fail(f"{wf.name} hâlâ rebase ile push ediyor")
            if "git push origin HEAD:main" in text:
                self.assertTrue(
                    "push_history.py" in text or "git merge -X ours" in text,
                    f"{wf.name} push'u kayıt kaybedebilir",
                )

    def test_the_script_is_in_the_repository(self) -> None:
        self.assertTrue((ROOT / "scripts" / "push_history.py").exists())

    def test_the_token_report_checks_the_chess_channel(self) -> None:
        """Chess tokeni rapora girmezse kanal bozuk sanilir."""
        text = (ROOT / ".github" / "workflows" / "token_health.yml").read_text(
            encoding="utf-8"
        )
        self.assertIn("YOUTUBE_TOKEN_CHESS", text)


if __name__ == "__main__":
    unittest.main()
