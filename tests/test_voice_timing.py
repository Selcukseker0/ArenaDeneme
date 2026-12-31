"""Tests for the way a quiz video is spoken.

Two voices at once are worse than a late answer, and an answer that is
cut off at the end of the video is worse than a short video. These tests
make sure the words are given room, and that the room is real.
"""

from __future__ import annotations

import subprocess
import unittest
from dataclasses import replace
from pathlib import Path

from shorts_engine.orbit_quiz import load_quiz_specs
from shorts_engine.services.quiz_voiceover import (
    NarrationLine,
    NarrationPlan,
    build_plan,
    estimate_line_seconds,
    fit_specs_to_voice,
    schedule,
    spoken_answer_text,
    spoken_cta_text,
    spoken_hook_text,
    spoken_question_text,
    voice_fits,
)
from shorts_engine.services.tts_service import trim_silence

REPO_ROOT = Path(__file__).resolve().parent.parent
PACK = REPO_ROOT / "shorts_engine" / "examples" / "packs" / "futbol_16_no_numara.json"


def _ffmpeg() -> str:
    import shutil

    import imageio_ffmpeg

    return shutil.which("ffmpeg") or imageio_ffmpeg.get_ffmpeg_exe()


def _specs():
    specs = load_quiz_specs(PACK)
    specs = [replace(spec, reveal_s=spec.reveal_s + 2.0) for spec in specs]
    specs[-1] = replace(specs[-1], reveal_s=specs[-1].reveal_s + 2.6)
    return specs


class VoiceRoomTests(unittest.TestCase):
    """Every card must stay up as long as the words that belong to it."""

    def test_the_video_is_long_enough_for_the_words(self) -> None:
        specs = fit_specs_to_voice(_specs())
        total = sum(spec.total_duration_s for spec in specs) + specs[0].hook_s

        spoken = 0.0
        for index in range(len(specs)):
            spoken += estimate_line_seconds(spoken_question_text(specs, index), "tr")
            spoken += estimate_line_seconds(spoken_answer_text(specs, index), "tr")
        spoken += estimate_line_seconds(spoken_cta_text(specs), "tr")
        spoken += estimate_line_seconds(spoken_hook_text(specs), "tr")

        self.assertGreater(
            total,
            spoken,
            "the video is shorter than the words that are said in it",
        )

    def test_the_reveal_waits_for_the_question(self) -> None:
        specs = fit_specs_to_voice(_specs())
        for index, spec in enumerate(specs):
            hops = max(0, len(spec.nodes) - 1)
            reveal = (
                spec.intro_s
                + hops * (spec.step_s + spec.hold_s)
                + spec.hold_s
                + spec.countdown_s
            )
            question = estimate_line_seconds(spoken_question_text(specs, index), "tr")
            self.assertGreater(
                reveal + spec.reveal_s,
                spec.intro_s + question,
                "the answer card comes before the question has been read",
            )

    def test_the_answer_card_outlasts_the_answer(self) -> None:
        specs = fit_specs_to_voice(_specs())
        for index, spec in enumerate(specs):
            answer = estimate_line_seconds(spoken_answer_text(specs, index), "tr")
            self.assertGreaterEqual(
                spec.reveal_s,
                answer,
                "the answer card goes before the answer has been said",
            )


class ScheduleTests(unittest.TestCase):
    """No two lines may be spoken at the same time."""

    def _plan(self, durations: list[float]) -> NarrationPlan:
        specs = fit_specs_to_voice(_specs())
        total = sum(spec.total_duration_s for spec in specs) + specs[0].hook_s
        plan = build_plan(specs, total_s=total)
        lines = [
            NarrationLine(
                start_s=line.start_s,
                text=line.text,
                kind=line.kind,
                latest_end_s=line.latest_end_s,
                optional=line.optional,
                duration_s=duration,
            )
            for line, duration in zip(plan.lines, durations)
        ]
        return NarrationPlan(lines=lines, total_s=total)

    def test_lines_never_talk_over_each_other(self) -> None:
        # The voice is slower than the estimate on purpose.
        durations = [3.4, 4.8, 5.6, 4.6, 5.5, 4.7, 5.9, 4.4]
        placed = schedule(self._plan(durations))
        self.assertTrue(placed)
        for earlier, later in zip(placed, placed[1:]):
            self.assertGreaterEqual(
                later.start_s,
                earlier.start_s + earlier.duration_s - 0.001,
                f"the {later.kind} line starts before the {earlier.kind} line ends",
            )

    def test_the_last_line_ends_with_the_video(self) -> None:
        durations = [1.8, 2.4, 3.2, 2.5, 3.1, 2.2, 3.0, 2.3]
        plan = self._plan(durations)
        placed = schedule(plan)
        last = placed[-1]
        self.assertLessEqual(
            last.start_s + last.duration_s,
            plan.total_s + 0.001,
            "the last line runs past the end of the video",
        )


class MeasuredVoiceTests(unittest.TestCase):
    """When the voice is measured, the room is built around it."""

    def test_the_measured_voice_is_used(self) -> None:
        specs = _specs()
        measured = {
            "hook": 2.0,
            "questions": [2.5, 2.6, 2.4],
            "answers": [4.0, 4.2, 3.9],
            "cta": 2.6,
        }
        fitted = fit_specs_to_voice(specs, measured=measured)
        for index, spec in enumerate(fitted):
            self.assertGreaterEqual(
                spec.reveal_s,
                measured["answers"][index],
                "the answer card is shorter than the answer that was measured",
            )

    def test_the_last_card_holds_the_answer_and_the_call(self) -> None:
        specs = _specs()
        measured = {
            "hook": 2.0,
            "questions": [2.5, 2.6, 2.4],
            "answers": [4.0, 4.2, 3.9],
            "cta": 2.6,
        }
        fitted = fit_specs_to_voice(specs, measured=measured)
        last = fitted[-1]
        self.assertGreaterEqual(
            last.reveal_s,
            measured["answers"][-1] + measured["cta"],
            "the last card does not hold both the answer and the call to action",
        )

    def test_a_video_that_is_too_short_is_caught(self) -> None:
        import json
        import tempfile

        with tempfile.TemporaryDirectory() as tmp:
            video = Path(tmp) / "video.mp4"
            video.write_bytes(b"0")
            report = {
                "narrated": True,
                "failed": False,
                "reason": "",
                "total_s": 20.0,
                "lines": [
                    {"kind": "hook", "start_s": 0.0, "duration_s": 3.0, "text": "a"},
                    {"kind": "question", "start_s": 3.2, "duration_s": 5.0, "text": "b"},
                    {"kind": "answer", "start_s": 4.0, "duration_s": 4.0, "text": "c"},
                ],
            }
            video.with_suffix(".voice.json").write_text(
                json.dumps(report), encoding="utf-8"
            )
            fits, reason = voice_fits(video)
            self.assertFalse(fits)
            self.assertIn("same time", reason)

    def test_a_video_that_is_long_enough_passes(self) -> None:
        import json
        import tempfile

        with tempfile.TemporaryDirectory() as tmp:
            video = Path(tmp) / "video.mp4"
            video.write_bytes(b"0")
            report = {
                "narrated": True,
                "failed": False,
                "reason": "",
                "total_s": 20.0,
                "lines": [
                    {"kind": "hook", "start_s": 0.0, "duration_s": 3.0, "text": "a"},
                    {"kind": "question", "start_s": 3.2, "duration_s": 5.0, "text": "b"},
                    {"kind": "answer", "start_s": 8.4, "duration_s": 4.0, "text": "c"},
                ],
            }
            video.with_suffix(".voice.json").write_text(
                json.dumps(report), encoding="utf-8"
            )
            fits, _ = voice_fits(video)
            self.assertTrue(fits)


class SpokenLineTests(unittest.TestCase):
    """A spoken line is measured without the silence around it."""

    def test_the_line_is_measured_after_the_silence_is_cut(self) -> None:
        import asyncio
        import tempfile
        from unittest import mock

        from shorts_engine.config import load_settings
        from shorts_engine.services.tts_service import synthesize_speech

        ffmpeg = _ffmpeg()
        settings = load_settings()

        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "line.mp3"

            async def fake_save(self, path: str) -> None:  # noqa: ANN001
                subprocess.run(
                    [
                        ffmpeg,
                        "-y",
                        "-f",
                        "lavfi",
                        "-i",
                        "anullsrc=r=24000:cl=mono:d=3",
                        "-f",
                        "lavfi",
                        "-i",
                        "sine=frequency=440:duration=2:sample_rate=24000",
                        "-filter_complex",
                        "[0:a][1:a]concat=n=2:v=0:a=1,volume=0.6",
                        "-c:a",
                        "libmp3lame",
                        "-b:a",
                        "48k",
                        path,
                    ],
                    capture_output=True,
                    check=True,
                )

            import edge_tts

            with mock.patch.object(edge_tts.Communicate, "save", fake_save):
                duration = asyncio.run(
                    synthesize_speech("Merhaba dünya", target, settings)
                )

        self.assertLess(duration, 3.0)
        self.assertGreater(duration, 1.0)


class RetryTests(unittest.TestCase):
    """The voice service fails now and then; the line is asked again."""

    def test_a_line_is_asked_for_again_when_the_voice_service_fails(self) -> None:
        import asyncio
        import tempfile
        from unittest import mock

        import edge_tts

        from shorts_engine.config import load_settings
        from shorts_engine.services.tts_service import synthesize_speech

        ffmpeg = _ffmpeg()
        settings = load_settings()
        calls = {"n": 0}

        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "line.mp3"

            async def flaky_save(self, path: str) -> None:  # noqa: ANN001
                calls["n"] += 1
                if calls["n"] < 3:
                    raise ConnectionError("ConnectionClosedBeforeAudio")
                subprocess.run(
                    [
                        ffmpeg,
                        "-y",
                        "-f",
                        "lavfi",
                        "-i",
                        "sine=frequency=440:duration=1:sample_rate=24000",
                        "-c:a",
                        "libmp3lame",
                        "-b:a",
                        "48k",
                        path,
                    ],
                    capture_output=True,
                    check=True,
                )

            with mock.patch.object(edge_tts.Communicate, "save", flaky_save):
                with mock.patch("shorts_engine.services.tts_service.asyncio.sleep"):
                    duration = asyncio.run(
                        synthesize_speech("Merhaba dünya", target, settings)
                    )

        self.assertEqual(calls["n"], 3)
        self.assertGreater(duration, 0.5)

    def test_a_line_that_never_works_gives_up_with_a_clear_message(self) -> None:
        import asyncio
        import tempfile
        from unittest import mock

        import edge_tts

        from shorts_engine.config import load_settings
        from shorts_engine.services.tts_service import synthesize_speech

        settings = load_settings()

        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "line.mp3"

            async def broken_save(self, path: str) -> None:  # noqa: ANN001
                raise ConnectionError("ConnectionClosedBeforeAudio")

            with mock.patch.object(edge_tts.Communicate, "save", broken_save):
                with mock.patch("shorts_engine.services.tts_service.asyncio.sleep"):
                    with self.assertRaises(RuntimeError) as caught:
                        asyncio.run(
                            synthesize_speech("Merhaba dünya", target, settings, attempts=2)
                        )

        self.assertIn("after 2 attempts", str(caught.exception))


class TrimSilenceTests(unittest.TestCase):
    """The pause before and after a line is not part of the line."""

    def test_the_words_between_two_pauses_are_kept(self) -> None:
        """A pause inside a line is part of the line, not silence to cut."""
        ffmpeg = _ffmpeg()
        import tempfile

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "line.mp3"
            # One second of silence, two seconds of sound, a pause, two
            # seconds of sound, one second of silence.
            subprocess.run(
                [
                    ffmpeg,
                    "-y",
                    "-f",
                    "lavfi",
                    "-i",
                    "anullsrc=r=24000:cl=mono:d=1",
                    "-f",
                    "lavfi",
                    "-i",
                    "sine=frequency=220:duration=2:sample_rate=24000",
                    "-f",
                    "lavfi",
                    "-i",
                    "anullsrc=r=24000:cl=mono:d=0.4",
                    "-f",
                    "lavfi",
                    "-i",
                    "sine=frequency=330:duration=2:sample_rate=24000",
                    "-f",
                    "lavfi",
                    "-i",
                    "anullsrc=r=24000:cl=mono:d=1",
                    "-filter_complex",
                    "[0:a][1:a][2:a][3:a][4:a]concat=n=5:v=0:a=1",
                    "-c:a",
                    "libmp3lame",
                    "-b:a",
                    "48k",
                    str(path),
                ],
                capture_output=True,
                check=True,
            )
            duration = trim_silence(path, ffmpeg)

        self.assertGreater(
            duration,
            3.8,
            "the second half of the line was cut off with the pause",
        )
        self.assertLess(duration, 5.2)

    def test_a_file_with_silence_is_shortened(self) -> None:
        ffmpeg = _ffmpeg()
        import tempfile

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "line.mp3"
            subprocess.run(
                [
                    ffmpeg,
                    "-y",
                    "-f",
                    "lavfi",
                    "-i",
                    "anullsrc=r=24000:cl=mono:d=7",
                    "-f",
                    "lavfi",
                    "-i",
                    "sine=frequency=440:duration=2:sample_rate=24000",
                    "-filter_complex",
                    "[0:a][1:a]concat=n=2:v=0:a=1,volume=0.6",
                    "-c:a",
                    "libmp3lame",
                    "-b:a",
                    "48k",
                    str(path),
                ],
                capture_output=True,
                check=True,
            )
            before = path.stat().st_size
            duration = trim_silence(path, ffmpeg)
            self.assertLess(duration, 3.0)
            self.assertGreater(path.stat().st_size, 0)
            self.assertGreater(before, 0)


if __name__ == "__main__":
    unittest.main()
