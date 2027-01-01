"""The channels must publish on their own schedule.

The schedules were taken out of the repository and handed to an outside
service. When that service stopped, every channel went quiet. The
schedule lives in the repository again, and each channel publishes on
its own hours.

A run that the schedule started replaces the run that is still going,
so a channel does not publish twice as many videos as it should. A run
that a person started is never cancelled.
"""
from __future__ import annotations

import unittest
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
WORKFLOWS = ROOT / ".github" / "workflows"

# The channel, the workflow that publishes it and the hours it publishes.
CHANNELS = {
    "daily_canvas_shorts.yml": ("0 11 * * *", "0 17 * * *"),
    "daily_chess_shorts.yml": ("0 12 * * *", "0 18 * * *"),
    "daily_data_shorts.yml": ("0 8 * * *", "0 14 * * *"),
    "daily_chat_stories.yml": ("0 9 * * *", "0 15 * * *"),
    "daily_shorts.yml": ("0 7 * * *", "0 13 * * *"),
}


def _load(name: str) -> dict:
    text = (WORKFLOWS / name).read_text(encoding="utf-8")
    return yaml.safe_load(text)


def _triggers(workflow: dict) -> dict:
    # "on" is read as True by the YAML parser.
    if True in workflow:
        return workflow[True]
    return workflow.get("on", {})


class ScheduleTests(unittest.TestCase):
    """Every channel publishes on its own hours."""

    def test_every_channel_has_a_schedule(self) -> None:
        for name, crons in CHANNELS.items():
            triggers = _triggers(_load(name))
            schedule = triggers.get("schedule")
            self.assertIsNotNone(schedule, f"{name} has no schedule")
            self.assertEqual(
                [entry["cron"] for entry in schedule],
                list(crons),
                f"{name} publishes at the wrong hours",
            )

    def test_the_schedule_still_allows_a_manual_run(self) -> None:
        for name in CHANNELS:
            triggers = _triggers(_load(name))
            self.assertIn("workflow_dispatch", triggers, name)

    def test_the_token_report_is_checked_every_week(self) -> None:
        triggers = _triggers(_load("token_health.yml"))
        schedule = triggers.get("schedule")
        self.assertIsNotNone(schedule)
        self.assertEqual([entry["cron"] for entry in schedule], ["0 8 * * 1"])

    def test_two_channels_do_not_publish_at_the_same_hour(self) -> None:
        """Two channels that start together make the queue wait."""
        hours: dict[str, str] = {}
        for name, crons in CHANNELS.items():
            for cron in crons:
                self.assertNotIn(
                    cron, hours, f"{name} and {hours.get(cron)} publish at {cron}"
                )
                hours[cron] = name


class ConcurrencyTests(unittest.TestCase):
    """A channel publishes one video at a time, but never loses one."""

    def test_every_channel_guards_its_own_run(self) -> None:
        for name in CHANNELS:
            concurrency = _load(name).get("concurrency")
            self.assertIsNotNone(concurrency, f"{name} has no concurrency group")
            self.assertTrue(concurrency.get("group"), name)

    def test_the_groups_are_of_their_own(self) -> None:
        groups = [_load(name)["concurrency"]["group"] for name in CHANNELS]
        self.assertEqual(len(groups), len(set(groups)))

    def test_a_manual_run_is_never_cancelled(self) -> None:
        """Only the run that the schedule started may be replaced."""
        for name in CHANNELS:
            concurrency = _load(name)["concurrency"]
            self.assertIn("schedule", str(concurrency.get("cancel-in-progress")), name)

    def test_the_workflow_pushes_the_history_with_the_script(self) -> None:
        for name in CHANNELS:
            text = (WORKFLOWS / name).read_text(encoding="utf-8")
            self.assertIn("push_history.py", text, name)


if __name__ == "__main__":
    unittest.main()
