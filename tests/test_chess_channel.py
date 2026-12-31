"""educatorChess kanali dogru baglandi mi?

Yeni bir kanal eklemek, sadece bir kuyruk eklemek degil. Zincirin
tamami baglanmazsa ya da yanlis baglanirsa sessizce bir yere vidolar
yayinlanir. Bu test zinciri tek tek denetler:

- kanal kaydi (registry) dogru handle'i tasiyor
- OAuth dosyasi, secret adi ve token yolu her yerde ayni
- iki kanalin kuyrugu birbirine karismiyor
- yukleyici dogru kuyruktan seciyor
- her iki kanalin gecmisi ayri dosyada
"""
from __future__ import annotations

import json
import unittest
from pathlib import Path

from shorts_engine.auto_canvas_upload import (
    CANVAS_QUEUE,
    CHESS_QUEUE,
    QUEUE_DEFAULTS,
    is_animation,
    load_history,
    pick_next,
    save_history,
)

ROOT = Path(__file__).resolve().parent.parent
CHESS_TOKEN = Path("shorts_engine/token_chess.json")
CHESS_SECRET = "YOUTUBE_TOKEN_CHESS"
CHESS_HISTORY = Path("shorts_engine/chess_upload_history.json")


class ChessChannelRegistryTests(unittest.TestCase):
    def test_the_registry_knows_the_chess_channel(self) -> None:
        from shorts_engine.channel_registry import load_registry

        registry = load_registry()
        self.assertIn("chess", registry)
        self.assertEqual(registry["chess"]["handle"], "educatorChess")
        self.assertNotIn("@", registry["chess"]["handle"])

    def test_the_registry_has_a_handle_for_every_channel(self) -> None:
        from shorts_engine.channel_registry import load_registry

        for name, entry in load_registry().items():
            with self.subTest(channel=name):
                self.assertTrue(entry.get("handle"), f"{name} has no handle")

    def test_the_chess_channel_only_needs_upload(self) -> None:
        """Bir sadece yukleyen kanal icin genis kapsam istemek gereksiz."""
        from shorts_engine.channel_registry import required_scopes
        from shorts_engine.services.youtube_client import YOUTUBE_UPLOAD_SCOPE

        self.assertEqual(required_scopes("chess"), (YOUTUBE_UPLOAD_SCOPE,))


class ChessTokenWiringTests(unittest.TestCase):
    """Her yerde ayni token dosyasi ve secret adi olmali."""

    def test_auth_setup_points_at_the_chess_token(self) -> None:
        from shorts_engine import auth_setup

        self.assertEqual(
            auth_setup.CHANNELS["chess"],
            ("shorts_engine/token_chess.json", CHESS_SECRET),
        )

    def test_authorise_channel_points_at_the_chess_token(self) -> None:
        from shorts_engine import authorise_channel

        self.assertEqual(
            authorise_channel.CHANNELS["chess"],
            (CHESS_SECRET, "shorts_engine/token_chess.json"),
        )

    def test_the_token_check_knows_the_chess_channel(self) -> None:
        import sys

        sys.path.insert(0, str(ROOT / "scripts"))
        try:
            import check_tokens
        finally:
            sys.path.pop(0)

        self.assertEqual(check_tokens.CHANNELS["chess"], "shorts_engine/token_chess.json")

    def test_every_channel_uses_a_different_token_file(self) -> None:
        """Iki kanal ayni token'i kullanirsa video yanlis yere gider."""
        from shorts_engine import auth_setup

        paths = [path for path, _ in auth_setup.CHANNELS.values()]
        self.assertEqual(len(paths), len(set(paths)))

    def test_every_channel_uses_a_different_secret(self) -> None:
        from shorts_engine import auth_setup

        secrets = [secret for _, secret in auth_setup.CHANNELS.values()]
        self.assertEqual(len(secrets), len(set(secrets)))


class ChessQueueTests(unittest.TestCase):
    def test_the_two_queues_do_not_overlap(self) -> None:
        canvas = {(i["folder"], i["seed"]) for i in CANVAS_QUEUE}
        chess = {(i["folder"], i["seed"]) for i in CHESS_QUEUE}
        self.assertEqual(canvas & chess, set())

    def test_the_chess_queue_holds_only_chess_videos(self) -> None:
        for item in CHESS_QUEUE:
            with self.subTest(folder=item["folder"]):
                folder = str(item["folder"])
                self.assertTrue(
                    "satranc" in folder or "acilis" in folder,
                    f"{folder} satranc kanali icin degil",
                )

    def test_every_chess_entry_passes_the_gates(self) -> None:
        kinds = QUEUE_DEFAULTS["chess"]["kinds"]
        for item in CHESS_QUEUE:
            with self.subTest(folder=item["folder"], seed=item["seed"]):
                self.assertTrue(is_animation(item, kinds))

    def test_the_chess_queue_has_no_narrated_piece(self) -> None:
        for item in CHESS_QUEUE:
            with self.subTest(folder=item["folder"]):
                self.assertNotEqual(item["kind"], "story")


class ChessUploaderTests(unittest.TestCase):
    def test_the_uploader_knows_both_queues(self) -> None:
        self.assertEqual(sorted(QUEUE_DEFAULTS), ["canvas", "chess"])

    def test_each_queue_has_its_own_history(self) -> None:
        canvas = QUEUE_DEFAULTS["canvas"]["history"]
        chess = QUEUE_DEFAULTS["chess"]["history"]
        self.assertNotEqual(canvas, chess)

    def test_each_queue_has_its_own_token(self) -> None:
        canvas = QUEUE_DEFAULTS["canvas"]["token"]
        chess = QUEUE_DEFAULTS["chess"]["token"]
        self.assertNotEqual(canvas, chess)

    def test_the_chess_queue_is_picked_from_the_chess_queue(self) -> None:
        chosen = pick_next([], CHESS_QUEUE, QUEUE_DEFAULTS["chess"]["kinds"])
        assert chosen is not None
        self.assertIn(chosen["folder"], {i["folder"] for i in CHESS_QUEUE})

    def test_the_canvas_queue_is_picked_from_the_canvas_queue(self) -> None:
        chosen = pick_next([], CANVAS_QUEUE)
        assert chosen is not None
        self.assertIn(chosen["folder"], {i["folder"] for i in CANVAS_QUEUE})

    def test_a_published_chess_video_is_not_picked_again(self) -> None:
        first = pick_next([], CHESS_QUEUE, QUEUE_DEFAULTS["chess"]["kinds"])
        assert first is not None
        history = [{"folder": first["folder"], "seed": first["seed"]}]
        second = pick_next(history, CHESS_QUEUE, QUEUE_DEFAULTS["chess"]["kinds"])
        assert second is not None
        self.assertNotEqual(
            (second["folder"], second["seed"]),
            (first["folder"], first["seed"]),
        )

    def test_the_chess_history_file_exists_and_is_a_list(self) -> None:
        path = ROOT / CHESS_HISTORY
        self.assertTrue(path.exists(), "chess_upload_history.json yok")
        self.assertIsInstance(json.loads(path.read_text(encoding="utf-8")), list)

    def test_the_history_round_trip_keeps_the_channel_apart(self) -> None:
        import tempfile

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "chess.json"
            save_history(path, [{"folder": "video15_satranc_mate", "seed": 42}])
            loaded = load_history(path)
            self.assertEqual(len(loaded), 1)
            self.assertEqual(loaded[0]["folder"], "video15_satranc_mate")


class ChessWorkflowTests(unittest.TestCase):
    """Workflow'lar ayni kanali ayni dosyaya baglamali."""

    WORKFLOWS = [
        "authorise_channel.yml",
        "cleanup_duplicates.yml",
        "daily_chess_shorts.yml",
        "delete_video.yml",
        "fix_titles.yml",
        "set_visibility.yml",
        "token_health.yml",
        "video_performance.yml",
    ]

    def test_every_workflow_that_touches_a_channel_knows_chess(self) -> None:
        for name in self.WORKFLOWS:
            path = ROOT / ".github" / "workflows" / name
            with self.subTest(workflow=name):
                self.assertTrue(path.exists(), f"{name} yok")
                text = path.read_text(encoding="utf-8")
                self.assertIn(
                    "token_chess.json",
                    text,
                    f"{name} chess tokenini bilmiyor",
                )

    def test_the_daily_workflow_publishes_the_chess_queue(self) -> None:
        text = (ROOT / ".github" / "workflows" / "daily_chess_shorts.yml").read_text(
            encoding="utf-8"
        )
        self.assertIn("--queue chess", text)
        self.assertIn("shorts_engine/chess_upload_history.json", text)

    def test_the_canvas_workflow_does_not_publish_the_chess_queue(self) -> None:
        text = (ROOT / ".github" / "workflows" / "daily_canvas_shorts.yml").read_text(
            encoding="utf-8"
        )
        self.assertNotIn("--queue chess", text)
        self.assertNotIn("token_chess.json", text)


if __name__ == "__main__":
    unittest.main()
