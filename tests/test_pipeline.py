"""Unit tests and a real FFmpeg render smoke test for shorts_engine."""

from __future__ import annotations

import json
import subprocess
import tempfile
import unittest
from io import BytesIO
from pathlib import Path
from unittest.mock import MagicMock

from PIL import Image

from shorts_engine.config import Settings
from shorts_engine.services.image_service import (
    build_image_url,
    validate_and_save_image,
)
from shorts_engine.services.llm_service import ShortContent, generate_short_content
from shorts_engine.services.transcriber import (
    WordTiming,
    build_ass_content,
    format_ass_timestamp,
)
from shorts_engine.services.video_engine import (
    build_ffmpeg_command,
    escape_ffmpeg_filter_path,
    render_video,
)
from shorts_engine.services.youtube_client import build_video_body


def _make_jpeg_bytes(width: int = 576, height: int = 1024, color: tuple[int, int, int] = (20, 40, 90)) -> bytes:
    buf = BytesIO()
    Image.new("RGB", (width, height), color).save(buf, format="JPEG")
    return buf.getvalue()


class ShortsEngineUnitTests(unittest.TestCase):
    def test_llm_service_parses_structured_json(self) -> None:
        payload = {
            "title": "Tarihin En <Garip> Paradoksu",
            "description": "Kısa açıklama #shorts #bilim",
            "tags": ["#bilim", "Bilim", "tarih", "paradoks"],
            "script": "Büyükbabamızı zamanda geriye gidip durdursaydık ne olurdu? "
            "İşte fiziğin ve felsefenin yüzyıllardır tartıştığı en ünlü paradoks.",
            "image_prompts": [f"cinematic vertical scene {i}" for i in range(5)],
        }
        fake_client = MagicMock()
        fake_response = MagicMock()
        fake_response.text = json.dumps(payload)
        fake_client.models.generate_content.return_value = fake_response

        settings = Settings(gemini_api_key="test-key", image_count=5)
        result = generate_short_content(settings, client=fake_client)

        self.assertIsInstance(result, ShortContent)
        self.assertNotIn("<", result.title)
        self.assertNotIn(">", result.title)
        self.assertEqual(result.tags, ["bilim", "tarih", "paradoks"])
        self.assertEqual(len(result.image_prompts), 5)

    def test_ass_subtitle_generation(self) -> None:
        self.assertEqual(format_ass_timestamp(0.0), "0:00:00.00")
        self.assertEqual(format_ass_timestamp(65.349), "0:01:05.35")

        words = [
            WordTiming("Merhaba", 0.0, 0.4),
            WordTiming("dünya", 0.4, 0.9),
            WordTiming("nasılsın", 1.0, 1.5),
        ]
        ass = build_ass_content(words, words_per_chunk=2)
        self.assertIn("PlayResX: 1080", ass)
        self.assertIn("PlayResY: 1920", ass)
        self.assertIn("&H0000FFFF&", ass)
        self.assertIn("MERHABA DÜNYA", ass)
        self.assertIn("NASILSIN", ass)

    def test_image_urls_and_validation(self) -> None:
        classic_cfg = Settings(pollinations_api_key="")
        classic_url = build_image_url("dark castle", classic_cfg, seed=123)
        self.assertIn("image.pollinations.ai/prompt/dark%20castle", classic_url)
        self.assertIn("nologo=true", classic_url)

        keyed_cfg = Settings(pollinations_api_key="sk_test")
        keyed_url = build_image_url("dark castle", keyed_cfg, seed=123)
        self.assertIn("gen.pollinations.ai/image/dark%20castle", keyed_url)
        self.assertNotIn("nologo=", keyed_url)

        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "ok.jpg"
            validate_and_save_image(_make_jpeg_bytes(576, 1024), out, 1080, 1920)
            with Image.open(out) as img:
                self.assertEqual(img.size, (1080, 1920))

            with self.assertRaises(ValueError):
                validate_and_save_image(b"not-an-image", Path(tmp) / "bad.jpg", 1080, 1920)

    def test_youtube_video_body(self) -> None:
        cfg = Settings(
            youtube_privacy_status="private",
            youtube_made_for_kids=False,
            youtube_contains_synthetic_media=True,
        )
        body = build_video_body("Test <Başlık>", "Açıklama #shorts", ["shorts", "bilim"], cfg)
        self.assertEqual(body["snippet"]["title"], "Test Başlık")
        self.assertEqual(body["status"]["privacyStatus"], "private")
        self.assertFalse(body["status"]["selfDeclaredMadeForKids"])
        self.assertTrue(body["status"]["containsSyntheticMedia"])
        self.assertFalse(body["paidProductPlacementDetails"]["hasPaidProductPlacement"])

    def test_ffmpeg_path_escaping(self) -> None:
        escaped = escape_ffmpeg_filter_path(Path("/tmp/my:dir/sub'title,[1].ass"))
        self.assertIn(r"\:", escaped)
        self.assertIn(r"\'", escaped)
        self.assertIn(r"\,", escaped)
        self.assertIn(r"\[", escaped)
        self.assertIn(r"\]", escaped)

    def test_real_ffmpeg_render_smoke(self) -> None:
        ffmpeg_bin = Path("/tmp/tools/bin/ffmpeg9")
        ffprobe_bin = Path("/tmp/tools/bin/ffprobe")
        if not ffmpeg_bin.exists() or not ffprobe_bin.exists():
            self.skipTest("Sandbox ffmpeg/ffprobe binaries not available.")

        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            images = []
            for i, color in enumerate([(15, 30, 80), (80, 20, 40)]):
                img_path = tmp_path / f"scene_{i:02d}.jpg"
                validate_and_save_image(_make_jpeg_bytes(576, 1024, color), img_path, 1080, 1920)
                images.append(img_path)

            audio_path = tmp_path / "audio.mp3"
            subprocess.run(
                [
                    str(ffmpeg_bin),
                    "-y",
                    "-f",
                    "lavfi",
                    "-i",
                    "sine=frequency=440:duration=2.0",
                    "-c:a",
                    "libmp3lame",
                    str(audio_path),
                ],
                check=True,
                capture_output=True,
            )

            ass_path = tmp_path / "subtitles.ass"
            ass_path.write_text(
                build_ass_content(
                    [
                        WordTiming("TEST", 0.0, 1.0),
                        WordTiming("SHORTS", 1.0, 2.0),
                    ],
                    words_per_chunk=1,
                ),
                encoding="utf-8",
            )

            out_mp4 = tmp_path / "out.mp4"
            cfg = Settings(
                ffmpeg_binary=str(ffmpeg_bin),
                ffprobe_binary=str(ffprobe_bin),
                video_fps=25,
                video_preset="ultrafast",
                video_crf=28,
            )
            cmd = build_ffmpeg_command(images, audio_path, ass_path, out_mp4, 2.0, cfg)
            self.assertIn("subtitles=", " ".join(cmd))

            rendered = render_video(images, audio_path, ass_path, out_mp4, 2.0, cfg)
            self.assertTrue(rendered.is_file())
            self.assertGreater(rendered.stat().st_size, 1000)

            probe = subprocess.run(
                [
                    str(ffprobe_bin),
                    "-v",
                    "error",
                    "-show_streams",
                    "-print_format",
                    "json",
                    str(rendered),
                ],
                check=True,
                capture_output=True,
                text=True,
            )
            streams = json.loads(probe.stdout)["streams"]
            v_stream = next(s for s in streams if s["codec_type"] == "video")
            a_stream = next(s for s in streams if s["codec_type"] == "audio")
            self.assertEqual(v_stream["codec_name"], "h264")
            self.assertEqual(v_stream["pix_fmt"], "yuv420p")
            self.assertEqual(v_stream["width"], 1080)
            self.assertEqual(v_stream["height"], 1920)
            self.assertEqual(a_stream["codec_name"], "aac")


if __name__ == "__main__":
    unittest.main()
