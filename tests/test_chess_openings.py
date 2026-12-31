"""Acilis fikirleri: dogrulama, kuyruk ve regresyon testleri.

Kapsam:
  - her ilke gercek bir aciilis pozisyonundan gelir (python-chess)
  - metin etkin egitim dilindedir, pasif yapi reddedilir
  - taslar font glifiyle degil vektor yolla cizilir
  - kuyrukta reddedilen puzzle formati geri donemez
  - farkli seed'ler gercekten farkli icerik uretir
"""
from __future__ import annotations

import importlib.util
import json
import shutil
import subprocess
import sys
import unittest
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
OPENINGS_DIR = ROOT / "canvas_shorts"
FOLDER = "video18_acilis_fikirleri"

try:
    import chess
except ModuleNotFoundError:  # pragma: no cover
    chess = None  # type: ignore[assignment]


def _load_generator():
    spec = importlib.util.spec_from_file_location(
        "make_chess_openings", OPENINGS_DIR / "make_chess_openings.py"
    )
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


def _load_uploader():
    sys.path.insert(0, str(ROOT))
    from shorts_engine import auto_canvas_upload

    return auto_canvas_upload


@unittest.skipIf(chess is None, "python-chess yok")
class OpeningPrincipleTests(unittest.TestCase):
    """Ilkeler gercek pozisyonlara dayanir."""

    def setUp(self) -> None:
        self.module = _load_generator()
        self.principles = self.module.load_principles()

    def test_every_principle_holds(self) -> None:
        for principle in self.principles:
            with self.subTest(principle=principle["id"]):
                self.module.validate(principle)

    def test_the_moves_are_real_chess_moves(self) -> None:
        """Hamleler yasal mi, yoksa uydurma mi?"""
        for principle in self.principles:
            with self.subTest(principle=principle["id"]):
                board = chess.Board()
                for uci in principle["moves"]:
                    move = chess.Move.from_uci(uci)
                    self.assertIn(move, board.legal_moves, f"{uci} yasal degil")
                    board.push(move)

    def test_an_arrow_starts_on_a_piece_and_ends_on_an_empty_square(self) -> None:
        """Ok gercekten bir hamleyi gostermeli."""
        for principle in self.principles:
            board = self.module.board_after(principle["moves"])
            with self.subTest(principle=principle["id"]):
                arrows = principle.get("arrows") or []
                self.assertTrue(arrows, "ok yok")
                for group in arrows:
                    for uci in group:
                        move = chess.Move.from_uci(uci)
                        self.assertIsNotNone(board.piece_at(move.from_square))
                        self.assertIsNone(board.piece_at(move.to_square))

    def test_the_text_is_active_teaching_language(self) -> None:
        """Pasif yapi ("... edilir") egitim dilinde olmaz."""
        for principle in self.principles:
            for key in ("title", "lead", "detail"):
                text = principle[key]
                with self.subTest(principle=principle["id"], field=key):
                    self.assertNotIn(" edilir", text)
                    self.assertNotIn("ilir ", text)
                    self.assertTrue(text.strip())

    def test_the_text_is_short_enough_to_read(self) -> None:
        """Uzun metin Shorts'ta okunmaz."""
        for principle in self.principles:
            with self.subTest(principle=principle["id"]):
                self.assertLessEqual(len(principle["lead"]), 60)
                self.assertLessEqual(len(principle["detail"]), 90)


@unittest.skipIf(chess is None, "python-chess yok")
class OpeningHtmlTests(unittest.TestCase):
    """Uretilen sayfa gorsel olarak dogru olmali."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.module = _load_generator()
        cls.principles = cls.module.load_principles()
        cls.html = cls.module.render_html(
            cls.principles, cls.module.SERIES_TITLE, cls.module.SERIES_SUB
        )

    def test_the_page_exists_on_disk(self) -> None:
        path = OPENINGS_DIR / FOLDER / "index.html"
        self.assertTrue(path.exists(), f"{FOLDER}/index.html yok")
        self.assertEqual(path.read_text(encoding="utf-8"), self.html)

    def test_the_pieces_are_vectors_not_font_glyphs(self) -> None:
        """Taslar font glifiyle cizilmemeli: her makinede farkli gorunur."""
        self.assertIn("CHESS_ART", self.html)
        self.assertIn("drawPiece", self.html)
        for glyph in "♔♕♖♗♘♙♚♛♜♝♞":
            self.assertNotIn(glyph, self.html)

    def test_the_page_has_no_narrative_tokens(self) -> None:
        """Anlatili video satranc kanalina ait degil."""
        uploader = _load_uploader()
        self.assertEqual(uploader.narrative_tokens_found(FOLDER), [])

    def test_the_seed_picks_the_principles(self) -> None:
        """Sayfa seed ile hangi uc fikri gosterecegini secer."""
        self.assertIn("Math.imul(st,1664525)", self.html)
        selected = self.module.select_for_seed(self.principles, 777)
        self.assertEqual(len(selected), 3)
        titles = [item["title"] for item in selected]
        self.assertEqual(len(set(titles)), 3, "bir fikir iki kez gosteriliyor")
        known = {item["title"] for item in self.principles}
        self.assertTrue(set(titles) <= known)

    def test_different_seeds_give_different_principles(self) -> None:
        """Ayni icerik iki kez uretilmemeli."""
        uploader = _load_uploader()
        seeds = [item["seed"] for item in uploader.CHESS_QUEUE]
        seen = {}
        for seed in seeds:
            key = tuple(p["id"] for p in self.module.select_for_seed(self.principles, seed))
            self.assertNotIn(
                key,
                seen,
                f"seed {seed} ve {seen.get(key)} ayni icerigi uretiyor",
            )
            seen[key] = seed


class OpeningSelectionTests(unittest.TestCase):
    """Secim kurali tek yerde yazilmis olmali."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.module = _load_generator()
        cls.principles = cls.module.load_principles()

    def test_the_page_and_the_generator_choose_the_same(self) -> None:
        """Sayfa ve uretic ayni fikirleri gostermeli."""
        script = """
        const fs=require('fs'),vm=require('vm');
        const {createCanvas}=require('@napi-rs/canvas');
        const html=fs.readFileSync('video18_acilis_fikirleri/index.html','utf8');
        const m=html.match(/<script>([\\s\\S]*?)<\\/script>/);
        const out={};
        for(const seed of JSON.parse(process.argv[1])){
          const canvasEl=createCanvas(720,1280);
          const sb={console:{log:()=>{}},document:{getElementById:()=>canvasEl},
                    location:{search:'?seed='+seed},URLSearchParams,Math,JSON,window:{}};
          sb.globalThis=sb; vm.createContext(sb); vm.runInContext(m[1],sb);
          out[seed]=sb.window.__SELECTED_TITLES__;
        }
        process.stdout.write(JSON.stringify(out));
        """
        seeds = [item["seed"] for item in _load_uploader().CHESS_QUEUE]
        result = subprocess.run(
            ["node", "-e", script, json.dumps(seeds)],
            capture_output=True,
            text=True,
            cwd=OPENINGS_DIR,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        page_choice = json.loads(result.stdout)
        for seed in seeds:
            with self.subTest(seed=seed):
                expected = [
                    item["title"]
                    for item in self.module.select_for_seed(self.principles, seed)
                ]
                self.assertEqual(page_choice[str(seed)], expected)

    def test_the_queue_titles_match_the_content(self) -> None:
        """Kuyruktaki baslik, gosterilen fikirlere ait olmali."""
        uploader = _load_uploader()
        for item in uploader.CHESS_QUEUE:
            with self.subTest(seed=item["seed"]):
                self.assertEqual(
                    item["title"], self.module.video_title(item["seed"], self.principles)
                )
                self.assertEqual(
                    item["desc"], self.module.video_desc(item["seed"], self.principles)
                )


@unittest.skipIf(chess is None, "python-chess yok")
class ChessQueueFormatTests(unittest.TestCase):
    """Reddedilen format geri donemez."""

    def setUp(self) -> None:
        self.uploader = _load_uploader()

    def test_the_chess_queue_holds_only_lessons(self) -> None:
        for item in self.uploader.CHESS_QUEUE:
            with self.subTest(folder=item["folder"], seed=item["seed"]):
                self.assertEqual(item["kind"], "lesson")

    def test_the_rejected_puzzle_format_cannot_come_back(self) -> None:
        """Eski puzzle kuyrugu geri eklenirse reddedilir."""
        kinds = self.uploader.QUEUE_DEFAULTS["chess"]["kinds"]
        stale = {
            "kind": "puzzle",
            "folder": "video15_satranc_mate",
            "seed": 42,
            "title": "SAH MAT BUL!",
            "desc": "eski format",
        }
        self.assertFalse(self.uploader.is_animation(stale, kinds))
        chosen = self.uploader.pick_next([], [stale], kinds)
        self.assertIsNone(chosen)

    def test_a_lesson_without_the_marker_is_rejected(self) -> None:
        """Dosya yanlissa tip belirtisi onu yakalar."""
        kinds = self.uploader.QUEUE_DEFAULTS["chess"]["kinds"]
        wrong = {
            "kind": "lesson",
            "folder": "video1_multiplying_balls",
            "seed": 42,
            "title": "x",
            "desc": "y",
        }
        self.assertFalse(self.uploader.is_animation(wrong, kinds))

    def test_no_seed_appears_twice_in_the_queue(self) -> None:
        keys = [(i["folder"], i["seed"]) for i in self.uploader.CHESS_QUEUE]
        self.assertEqual(len(keys), len(set(keys)))

    def test_the_titles_name_the_lesson(self) -> None:
        for item in self.uploader.CHESS_QUEUE:
            with self.subTest(seed=item["seed"]):
                self.assertIn("AÇILIŞ", item["title"].upper())
                self.assertTrue(item["desc"].strip())


class OpeningVoiceTests(unittest.TestCase):
    """Anlatim sesi satirlari dogru yere oturur."""

    @classmethod
    def setUpClass(cls) -> None:
        spec = importlib.util.spec_from_file_location(
            "synth_audio", OPENINGS_DIR / "synth_audio.py"
        )
        module = importlib.util.module_from_spec(spec)
        assert spec.loader is not None
        spec.loader.exec_module(module)
        cls.module = module

    def test_every_principle_has_a_spoken_line(self) -> None:
        module = _load_generator()
        for principle in module.load_principles():
            with self.subTest(principle=principle["id"]):
                voice = principle.get("voice", "")
                self.assertTrue(voice.strip(), "konusacak bir cumle yok")
                self.assertLessEqual(len(voice), 90)

    def test_the_page_asks_for_the_line(self) -> None:
        html = (OPENINGS_DIR / FOLDER / "index.html").read_text(encoding="utf-8")
        self.assertIn("type:'speak'", html)
        self.assertIn("p.voice", html)

    def test_the_line_lands_on_the_frame_that_shows_it(self) -> None:
        """Ses, fikrin basladigi karede baslamali."""
        spoken: list[str] = []

        def fake_speak(text: str, out_path: Path) -> None:
            spoken.append(text)
            out_path.write_bytes(b"not really an mp3")

        def fake_decode(mp3_path: Path, work_dir: Path):
            return [0.5] * 441  # one tenth of a second

        self.module._speak = fake_speak
        self.module._decode_to_samples = fake_decode
        buf = [0.0] * 44100 * 10
        events = [{"t": 2.0, "type": "speak", "text": "Merkezi kontrol et."}]
        landed = self.module.add_voice(buf, events, Path("/tmp"))

        self.assertEqual(landed, 1)
        self.assertEqual(spoken, ["Merkezi kontrol et."])
        self.assertGreater(buf[int(2.0 * 44100)], 0.0)
        self.assertEqual(buf[int(2.0 * 44100) - 1], 0.0)

    def test_a_missing_voice_does_not_stop_the_video(self) -> None:
        """Ses servisi calismazsa da ses dosyasi yazilir."""

        def broken_speak(text: str, out_path: Path) -> None:
            raise RuntimeError("no network")

        self.module._speak = broken_speak
        self.module.VOICE_RETRY_WAIT_S = 0
        buf = [0.0] * 44100
        events = [{"t": 1.0, "type": "speak", "text": "Merkezi kontrol et."}]
        landed = self.module.add_voice(buf, events, Path("/tmp"))
        self.assertEqual(landed, 0)


@unittest.skipIf(chess is None, "python-chess yok")
class OpeningRenderTests(unittest.TestCase):
    """Cizim tarayicisiz olusturulup olculur."""

    @unittest.skipIf(shutil.which("node") is None, "node yok")
    def test_the_layout_is_not_broken(self) -> None:
        result = subprocess.run(
            [
                "node",
                str(OPENINGS_DIR / "render_frames.js"),
                FOLDER,
                "--seed",
                "42",
                "--out",
                "/tmp/chess_openings_layout",
                "--at",
                "0,540,1080",
            ],
            capture_output=True,
            text=True,
            cwd=ROOT,
        )
        self.assertEqual(result.returncode, 0, result.stderr)

    @unittest.skipIf(shutil.which("node") is None, "node yok")
    def test_the_frames_are_not_empty(self) -> None:
        out = Path("/tmp/chess_openings_pixels")
        result = subprocess.run(
            [
                "node",
                str(OPENINGS_DIR / "render_frames.js"),
                FOLDER,
                "--seed",
                "42",
                "--out",
                str(out),
                "--at",
                "300",
            ],
            capture_output=True,
            text=True,
            cwd=ROOT,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        png = out / "frame_00300.png"
        self.assertTrue(png.exists())
        self.assertGreater(png.stat().st_size, 5000)


if __name__ == "__main__":
    unittest.main()
