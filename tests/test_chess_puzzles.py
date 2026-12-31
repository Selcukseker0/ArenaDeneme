"""Satranc bulmacalari dogru mu, kanala uygun mu?

Uc sey birden korunuyor:

1. **Pozisyonlar gercek.** `python-chess` her bulmacayi tekrar tekrar
   denetler: dogru cevap mat mi, yanlis secenekler mat degil mi.
   Yanlis bir hamle gostermek, izleyiciye yanlis cevap vermektir.
2. **Sayfa veriyle ayni.** `index.html` yeniden uretildiginde ayni
   cikmalidir; bulmaca JSON'u degistirilip sayfa unutulursa
   videoda eski pozisyon kalir.
3. **Kanal kurali.** Satranc bulmacalari animasyon kanalina ait:
   narratif degil, bu yuzden iki kapidan da geçmeli.
"""
from __future__ import annotations

import json
import re
import shutil
import subprocess
import unittest
from pathlib import Path

from shorts_engine.auto_canvas_upload import (
    CANVAS_QUEUE,
    CHESS_QUEUE,
    QUEUE_DEFAULTS,
    is_animation,
    narrative_tokens_found,
)

ROOT = Path(__file__).resolve().parent.parent
CANVAS_ROOT = ROOT / "canvas_shorts"
PUZZLE_FILE = CANVAS_ROOT / "chess_puzzles.json"
GENERATOR = CANVAS_ROOT / "make_chess_short.py"
CHECKER = CANVAS_ROOT / "check_render.js"

try:
    import chess
except ModuleNotFoundError:  # pragma: no cover
    chess = None  # type: ignore[assignment]

CHESS_FOLDERS = [
    "video15_satranc_mate",
    "video16_satranc_findthesquare",
    "video17_satranc_guessthepiece",
]

# Reddedilen bulmaca formati artik kuyrukta degil. Sayfalari duruyor
# (gecmis), ama yayinlanmiyor.
RETIRED_CHESS_FOLDERS = CHESS_FOLDERS

# Yayinlanan icerik: acilis fikirleri.
LESSON_FOLDER = "video18_acilis_fikirleri"


def _load_generator():
    import importlib.util

    spec = importlib.util.spec_from_file_location("make_chess_short", GENERATOR)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class ChessPuzzleTests(unittest.TestCase):
    """Pozisyonlar gercek mi?"""

    @unittest.skipIf(chess is None, "python-chess kurulu degil")
    def test_every_puzzle_is_correct(self) -> None:
        module = _load_generator()
        puzzles = module.load_puzzles()
        count = module.validate_all(puzzles)
        self.assertGreater(count, 0, "hic bulmaca yok")

    @unittest.skipIf(chess is None, "python-chess kurulu degil")
    def test_a_mate_puzzle_really_mates(self) -> None:
        """Yanlis bir mat, bulmacayi bozar."""
        module = _load_generator()
        puzzles = module.load_puzzles()
        for puzzle in puzzles["mate_in_1"]:
            with self.subTest(puzzle=puzzle["id"]):
                board = chess.Board(puzzle["fen"])
                board.push(chess.Move.from_uci(puzzle["mate"]))
                self.assertTrue(
                    board.is_checkmate(),
                    f"{puzzle['id']}: verilen hamle mat degil",
                )

    @unittest.skipIf(chess is None, "python-chess kurulu degil")
    def test_no_wrong_option_is_also_a_mate(self) -> None:
        module = _load_generator()
        puzzles = module.load_puzzles()
        for puzzle in puzzles["mate_in_1"]:
            board = chess.Board(puzzle["fen"])
            for wrong in puzzle.get("wrong", []):
                with self.subTest(puzzle=puzzle["id"], wrong=wrong):
                    board.push(chess.Move.from_uci(wrong))
                    self.assertFalse(board.is_checkmate())
                    board.pop()

    @unittest.skipIf(chess is None, "python-chess kurulu degil")
    def test_attack_squares_are_the_real_ones(self) -> None:
        module = _load_generator()
        puzzles = module.load_puzzles()
        for puzzle in puzzles["find_the_square"]:
            board = chess.Board(puzzle["fen"])
            piece = next(
                s for s in chess.SQUARES
                if board.piece_at(s) is not None
                and board.piece_at(s).piece_type != chess.KING
            )
            with self.subTest(puzzle=puzzle["id"]):
                self.assertEqual(
                    {chess.square_name(s) for s in board.attacks(piece)},
                    set(puzzle["attacks"]),
                )


class ChessPageTests(unittest.TestCase):
    """Sayfa veriyle ayni mi, cizilebiliyor mu?"""

    def test_every_chess_page_matches_its_puzzles(self) -> None:
        """Sayfa yeniden uretildiginde ayni cikmali.

        Bulmaca JSON'u degisip sayfa unutulursa video eski pozisyonu
        gosterir ve izleyici yanlis cevabi hakli cikar.
        """
        module = _load_generator()
        puzzles = module.load_puzzles()
        kinds = {
            "video15_satranc_mate": "mate_in_1",
            "video16_satranc_findthesquare": "find_the_square",
            "video17_satranc_guessthepiece": "guess_the_piece",
        }
        for folder, kind in kinds.items():
            with self.subTest(folder=folder):
                title, subtitle = module.VIDEO_TITLES[kind]
                fresh = module.render_html(kind, puzzles[kind], title, subtitle)
                on_disk = (CANVAS_ROOT / folder / "index.html").read_text(encoding="utf-8")
                self.assertEqual(
                    fresh,
                    on_disk,
                    f"{folder}/index.html yeniden uretilmeli",
                )

    @unittest.skipIf(shutil.which("node") is None, "node yok")
    def test_every_chess_page_draws_without_error(self) -> None:
        """Tarayici olmadan butun video gezilir."""
        for folder in CHESS_FOLDERS:
            for seed in (42, 777):
                with self.subTest(folder=folder, seed=seed):
                    result = subprocess.run(
                        ["node", str(CHECKER), folder, "--seed", str(seed)],
                        capture_output=True,
                        text=True,
                        cwd=ROOT,
                    )
                    self.assertEqual(
                        result.returncode,
                        0,
                        f"{folder} seed={seed} cizilemedi:\n{result.stderr}",
                    )

    @unittest.skipIf(shutil.which("node") is None, "node yok")
    def test_different_seeds_give_different_videos(self) -> None:
        """Ayni klasor, farkli seed: farkli video olmali."""
        for folder in CHESS_FOLDERS:
            signatures = set()
            for seed in (42, 777, 314):
                result = subprocess.run(
                    ["node", str(CHECKER), folder, "--seed", str(seed)],
                    capture_output=True,
                    text=True,
                    cwd=ROOT,
                )
                self.assertEqual(result.returncode, 0, result.stderr)
                signatures.add(result.stdout.strip().split("imza")[-1].strip())
            with self.subTest(folder=folder):
                self.assertGreater(
                    len(signatures),
                    1,
                    f"{folder}: seed icerigi degistirmiyor, her video ayni olur",
                )

    def test_the_board_in_the_page_matches_the_fen(self) -> None:
        """Sahnedeki taslar FEN ile ayni yerde mi?

        Solda ust: a8, sagda alt: h1.
        """
        module = _load_generator()
        puzzles = module.load_puzzles()
        for kind, folder in (
            ("mate_in_1", "video15_satranc_mate"),
            ("find_the_square", "video16_satranc_findthesquare"),
            ("guess_the_piece", "video17_satranc_guessthepiece"),
        ):
            title, subtitle = module.VIDEO_TITLES[kind]
            html = module.render_html(kind, puzzles[kind], title, subtitle)
            match = re.search(r"const DATA=(\[.*?\]);", html, re.S)
            assert match, f"{folder}: DATA bulunamadi"
            data = json.loads(match.group(1))
            self.assertEqual(len(data), len(puzzles[kind]))
            for item, puzzle in zip(data, puzzles[kind]):
                expected = module._board_rows(chess.Board(puzzle["fen"]))
                with self.subTest(folder=folder, puzzle=puzzle["id"]):
                    self.assertEqual(len(item["rows"]), 8)
                    self.assertEqual(len(item["rows"][0]), 8)
                    self.assertEqual(item["rows"], expected)

    @unittest.skipIf(shutil.which("node") is None, "node yok")
    def test_the_layout_is_not_broken(self) -> None:
        """Basliklar ortalanmis ve cerceveye tasmamis olmali.

        Bu, tarayici olmadan pikselden olculur: bir baslik sola
        dayanip saga dogru kacarsa ya da cerceveyi tasarsa yakalanir.
        """
        frames = "0,204,636,1068"
        for folder in CHESS_FOLDERS:
            with self.subTest(folder=folder):
                result = subprocess.run(
                    [
                        "node",
                        str(ROOT / "canvas_shorts" / "render_frames.js"),
                        folder,
                        "--seed",
                        "42",
                        "--out",
                        "/tmp/chess_layout_check",
                        "--at",
                        frames,
                    ],
                    capture_output=True,
                    text=True,
                    cwd=ROOT,
                )
                self.assertEqual(
                    result.returncode,
                    0,
                    f"{folder} yerlesimi bozuk:\n{result.stderr}",
                )

    def test_the_correct_option_points_at_the_right_squares(self) -> None:
        """Dogru secenegin hamlesi sayfadaki tahtada gecerli mi?

        Gosterilen ok, FEN'deki tasin gercekten bulundugu kareden
        baslamali.
        """
        module = _load_generator()
        puzzles = module.load_puzzles()
        title, subtitle = module.VIDEO_TITLES["mate_in_1"]
        html = module.render_html("mate_in_1", puzzles["mate_in_1"], title, subtitle)
        match = re.search(r"const DATA=(\[.*?\]);", html, re.S)
        assert match
        data = json.loads(match.group(1))
        for item, puzzle in zip(data, puzzles["mate_in_1"]):
            board = chess.Board(puzzle["fen"])
            with self.subTest(puzzle=puzzle["id"]):
                self.assertEqual(item["correctIndex"], 0)
                move = item["options"][0]["move"]
                self.assertEqual(move, puzzle["mate"])
                piece = board.piece_at(chess.Move.from_uci(move).from_square)
                self.assertIsNotNone(piece, "okun ucunda tas yok")
                self.assertTrue(board.is_legal(chess.Move.from_uci(move)))


class ChessChannelTests(unittest.TestCase):
    """Satranc bulmacalari kanalin kurallarina uyuyor mu?"""

    def test_chess_entries_are_in_the_queue(self) -> None:
        """Kuyruktaki her sayfa diskte de var olmali."""
        for item in CHESS_QUEUE:
            with self.subTest(folder=item["folder"]):
                self.assertTrue((CANVAS_ROOT / item["folder"] / "index.html").exists())

    def test_the_retired_puzzle_format_is_not_queued_again(self) -> None:
        """Reddedilen bulmaca formati kuyruga donemez."""
        queued = {item["folder"] for item in CHESS_QUEUE}
        for folder in RETIRED_CHESS_FOLDERS:
            with self.subTest(folder=folder):
                self.assertNotIn(folder, queued)

    def test_chess_videos_are_not_in_the_canvas_queue(self) -> None:
        """Satranc, animasyon kanalina degil kendi kanalina ait."""
        canvas_folders = {str(item["folder"]) for item in CANVAS_QUEUE}
        for folder in [*CHESS_FOLDERS, LESSON_FOLDER]:
            with self.subTest(folder=folder):
                self.assertNotIn(folder, canvas_folders)

    def test_chess_entries_are_lessons(self) -> None:
        """Kanal artik egitim icerigi yayinliyor, bulmaca degil."""
        for item in CHESS_QUEUE:
            with self.subTest(folder=item["folder"], seed=item["seed"]):
                self.assertEqual(item["kind"], "lesson")

    def test_chess_entries_pass_the_channel_gates(self) -> None:
        kinds = QUEUE_DEFAULTS["chess"]["kinds"]
        for item in CHESS_QUEUE:
            with self.subTest(folder=item["folder"], seed=item["seed"]):
                self.assertTrue(
                    is_animation(item, kinds),
                    "satranc icerigi kendi kanalinin iki kapisindan da geçmeli",
                )

    def test_chess_pages_are_not_narrated(self) -> None:
        for folder in [*CHESS_FOLDERS, LESSON_FOLDER]:
            with self.subTest(folder=folder):
                self.assertEqual(
                    narrative_tokens_found(folder),
                    [],
                    "satranc bulmacasi anlatili bir video degil",
                )

    def test_every_chess_page_exists(self) -> None:
        for folder in [*CHESS_FOLDERS, LESSON_FOLDER]:
            with self.subTest(folder=folder):
                self.assertTrue((CANVAS_ROOT / folder / "index.html").exists())


if __name__ == "__main__":
    unittest.main()
