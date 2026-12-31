"""The hold that keeps a measurement clean.

While the Turkish channel is being measured, a new video would put a
third title format on the channel and the result would stop meaning
anything. A pack that carries ``"hold": true`` is therefore skipped by
the uploader, and it stays on the shelf until the decision is made
with ``shorts_engine.release_packs``.

These tests hold the two halves of that promise together: the uploader
really skips a held pack, and the release tool really lifts the hold
and writes the title format that won.
"""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from shorts_engine.auto_upload import is_on_hold, list_packs, pick_next_pack
from shorts_engine.release_packs import (
    TITLE_FORMATS,
    held_packs,
    release_pack,
    turkish_lower,
)


class _Pack:
    """A pack file that is written on the spot, so the test owns it."""

    def __init__(self, folder: Path, name: str, **extra: object) -> None:
        self.path = folder / name
        data = {
            "series": "FUTBOL",
            "language": "tr",
            "fps": 30,
            "cta": "Yoruma yaz!",
            "hook": "3 EFSANEVİ 9 NUMARAYI KAÇ/3 TANIYORSUN?",
            "voice": {
                "hook": "Üç efsanevi dokuz numarayı kaçta tanıyorsun?",
                "questions": ["a", "b", "c"],
                "answers": ["d", "e", "f"],
                "cta": "Yoruma yaz!",
            },
            "quizzes": [],
        }
        data.update(extra)
        self.path.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")


class HoldDetectionTests(unittest.TestCase):
    def test_a_pack_without_hold_is_not_held(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            pack = _Pack(Path(tmp), "a.json")
            self.assertFalse(is_on_hold(pack.path))

    def test_a_pack_with_hold_is_held(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            pack = _Pack(Path(tmp), "b.json", hold=True)
            self.assertTrue(is_on_hold(pack.path))

    def test_a_broken_pack_is_not_held(self) -> None:
        """A pack that cannot be read is broken, not waiting.

        The quality gate has to report it. If a broken pack were read
        as "held", the channel would quietly go silent instead of
        failing loudly.
        """
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "broken.json"
            path.write_text("{not json", encoding="utf-8")
            self.assertFalse(is_on_hold(path))

    def test_a_missing_pack_is_not_held(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            self.assertFalse(is_on_hold(Path(tmp) / "nope.json"))


class PickNextPackTests(unittest.TestCase):
    def test_a_held_pack_is_not_picked(self) -> None:
        import shorts_engine.auto_upload as auto_upload

        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            _Pack(folder, "01_held.json", hold=True)
            _Pack(folder, "02_free.json")
            original = auto_upload.PACKS_ROOT
            auto_upload.PACKS_ROOT = folder
            try:
                chosen = pick_next_pack("tr", {})
            finally:
                auto_upload.PACKS_ROOT = original
            self.assertIsNotNone(chosen)
            self.assertEqual(chosen.name, "02_free.json")

    def test_a_published_pack_is_not_picked_again(self) -> None:
        import shorts_engine.auto_upload as auto_upload

        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            _Pack(folder, "01_done.json")
            _Pack(folder, "02_free.json")
            # The history stores the path the uploader sees, which is
            # the pack root joined with the file name.
            history = {"tr": [{"pack": (folder / "01_done.json").as_posix()}]}
            original = auto_upload.PACKS_ROOT
            auto_upload.PACKS_ROOT = folder
            try:
                chosen = pick_next_pack("tr", history)
            finally:
                auto_upload.PACKS_ROOT = original
            self.assertIsNotNone(chosen)
            self.assertEqual(chosen.name, "02_free.json")

    def test_nothing_is_picked_when_everything_is_held(self) -> None:
        import shorts_engine.auto_upload as auto_upload

        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            _Pack(folder, "01_held.json", hold=True)
            _Pack(folder, "02_held.json", hold=True)
            original = auto_upload.PACKS_ROOT
            auto_upload.PACKS_ROOT = folder
            try:
                chosen = pick_next_pack("tr", {})
            finally:
                auto_upload.PACKS_ROOT = original
            self.assertIsNone(chosen)


class ReleaseTests(unittest.TestCase):
    def test_releasing_lifts_the_hold(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            pack = _Pack(Path(tmp), "held.json", hold=True)
            self.assertTrue(release_pack(pack.path))
            data = json.loads(pack.path.read_text(encoding="utf-8"))
            self.assertNotIn("hold", data)

    def test_a_pack_that_is_not_held_is_left_alone(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            pack = _Pack(Path(tmp), "free.json")
            before = pack.path.read_text(encoding="utf-8")
            self.assertFalse(release_pack(pack.path))
            self.assertEqual(pack.path.read_text(encoding="utf-8"), before)

    def test_the_winning_format_is_written_into_the_hook(self) -> None:
        for winner in ("a", "b"):
            with self.subTest(winner=winner), tempfile.TemporaryDirectory() as tmp:
                pack = _Pack(
                    Path(tmp),
                    "held.json",
                    hold=True,
                    use_winner_hook=True,
                    winner_hook_subject="9 NUMARAYI",
                )
                self.assertTrue(release_pack(pack.path, winner=winner))
                data = json.loads(pack.path.read_text(encoding="utf-8"))
                self.assertEqual(
                    data["hook"], TITLE_FORMATS[winner]["hook"].format(subject="9 NUMARAYI")
                )
                self.assertIn(
                    data["voice"]["hook"],
                    TITLE_FORMATS[winner]["voice_hook"].format(
                        subject_lower=turkish_lower("9 NUMARAYI")
                    ),
                )
                self.assertNotIn("numarayi", data["voice"]["hook"])
                self.assertNotIn("use_winner_hook", data)
                self.assertNotIn("winner_hook_subject", data)

    def test_a_pack_that_does_not_ask_for_it_keeps_its_own_hook(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            pack = _Pack(Path(tmp), "held.json", hold=True)
            before = json.loads(pack.path.read_text(encoding="utf-8"))["hook"]
            self.assertTrue(release_pack(pack.path, winner="b"))
            data = json.loads(pack.path.read_text(encoding="utf-8"))
            self.assertEqual(data["hook"], before)

    def test_a_pack_without_a_subject_is_not_released(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            pack = _Pack(Path(tmp), "held.json", hold=True, use_winner_hook=True)
            self.assertFalse(release_pack(pack.path, winner="a"))
            data = json.loads(pack.path.read_text(encoding="utf-8"))
            self.assertTrue(data.get("hold"))


class RealRepositoryTests(unittest.TestCase):
    """The packs that are actually on the shelf have to behave."""

    def test_every_held_pack_carries_the_winner_subject(self) -> None:
        for pack in list_packs("tr"):
            if not is_on_hold(pack):
                continue
            data = json.loads(pack.read_text(encoding="utf-8"))
            self.assertTrue(
                data.get("use_winner_hook"),
                f"{pack.name} is held but does not ask for the winning hook",
            )
            self.assertTrue(
                str(data.get("winner_hook_subject", "")).strip(),
                f"{pack.name} is held but carries no subject",
            )

    def test_the_release_tool_finds_the_held_packs(self) -> None:
        held = held_packs("tr")
        self.assertTrue(held, "there is no pack on hold for the Turkish channel")


if __name__ == "__main__":
    unittest.main()
