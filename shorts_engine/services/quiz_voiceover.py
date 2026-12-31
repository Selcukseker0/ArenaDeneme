"""Turkish narration for the Orbit Quiz videos.

The quiz videos used to ship with sound effects only: a whoosh when the orb
lands, a pop on the reveal. Not one word was ever spoken.

That is a real problem. A Short is watched on a phone in a queue, half the
time with the sound off, and the whole point of this format is that the
viewer has to *guess* — a guess needs a question in their ears, not only on
the screen. A clear voiceover is the single change that lifts average view
duration the most on Shorts.

The narration is built from the pack itself — the hook, the question, the
answer and the CTA — and placed on the very same timeline the renderer
uses, so every line lands on the frame that shows it.

A pack may carry its own spoken lines under a ``"voice"`` block, because
some text reads well on a screen but badly out loud ("KAÇ/3" is "üçte kaç").
Without one, a spoken form is derived from the on-screen text.

If the speech service cannot be reached the video is still rendered, with
the sound effects only: a missing voice must never cost a whole upload.
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
import shutil
import subprocess
import tempfile
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any, Sequence

from shorts_engine.config import Settings
from shorts_engine.services.tts_service import synthesize_speech

logger = logging.getLogger(__name__)

# How much room a line may take past its slot before it is dropped. The
# optional lines (the fact under the answer) go first when time runs out.
OVERRUN_TOLERANCE_S = 0.45

# The gap between two spoken lines, so the ear can separate them.
LINE_GAP_S = 0.12

# How much of the end of the video belongs to the call to action.
CTA_SLOT_S = 2.6

# When two lines want the same moment, this order decides which one goes
# first. The answer has to be heard before the call to action, and the
# question before the answer it belongs to.
LINE_PRIORITY = {"hook": 0, "question": 1, "answer": 2, "fact": 3, "cta": 4}


@dataclass(frozen=True)
class NarrationLine:
    """One spoken line and where it belongs on the timeline."""

    start_s: float
    text: str
    kind: str
    latest_end_s: float = 0.0
    optional: bool = False
    duration_s: float = 0.0
    path: Path | None = None


@dataclass
class NarrationPlan:
    """The lines of a whole video and the total length they must fit into."""

    lines: list[NarrationLine] = field(default_factory=list)
    total_s: float = 0.0


# The letters that make a Turkish word different from an English one.
_TURKISH_ONLY = "İĞÜŞÖÇığüşıöç"


def _speakable_word(word: str) -> str:
    """Turn a shouted word into one that can be said."""
    if not word.isupper() or len(word) <= 2:
        return word
    if any(letter in word for letter in _TURKISH_ONLY):
        # Turkish casing: "EFSANESİNİ" becomes "Efsanesini".
        lowered = word.replace("İ", "i").replace("I", "ı").lower()
        return lowered[:1].upper() + lowered[1:]
    # Plain Latin letters: "MESSI" becomes "Messi", not "Messı".
    return word.capitalize()


def to_speech(text: str) -> str:
    """Turn on-screen text into something worth hearing.

    ``"3 FUTBOL EFSANESİNİ KAÇ/3 TANIYORSUN?"`` is a good headline and a
    terrible sentence to read out loud. This rewrites the parts that do not
    survive being spoken: the score format, the hashtags, the shouting.
    """
    out = " ".join(str(text).split())
    out = re.sub(r"#\s*shorts", " ", out, flags=re.IGNORECASE)
    out = re.sub(r"\bkaç\s*/\s*3\b", "üçte kaç", out, flags=re.IGNORECASE)
    out = re.sub(r"\b3\s*/\s*3\b", "üçte üç", out, flags=re.IGNORECASE)
    out = re.sub(r"\b3'te\b", "üçte", out, flags=re.IGNORECASE)
    out = re.sub(r"\b(\d+)\s*/\s*(\d+)\b", r"\1de \2", out)
    out = out.replace("\u2022", ",").replace("\u2014", ",").replace("\u2013", ",")
    out = re.sub(r"\s*/\s*", " ", out)
    # Shouting is softened, so that a headline is read as a sentence.
    # Turkish has its own rules here: the lower case of "İ" is "i", not
    # "i̇", and a speech engine that is handed the decomposed form
    # reads it badly.
    out = " ".join(_speakable_word(word) for word in out.split())
    out = re.sub(r"\s+", " ", out)
    out = re.sub(r"\s+([,.;:!?])", r"\1", out)
    return out.strip(" .,!?:;-")


# A voice for each language the channels publish in.
VOICE_BY_LANGUAGE = {
    "tr": "tr-TR-AhmetNeural",
    "en": "en-US-GuyNeural",
}

# The words that give a language away. A pack that is written in English
# must be spoken by an English voice.
_TURKISH_CHARS = re.compile(r"[çğıöşüÇĞİÖŞÜ]")
_TURKISH_WORDS = re.compile(
    r"(?:^|\s)(?:ve|ile|için|olarak|çünkü|nedir|kaç|kim|şu|bu|bir)(?:\s|$)",
    re.IGNORECASE | re.MULTILINE,
)


def detect_language(text: str) -> str:
    """Guess whether a text is Turkish or English.

    The guess is only used to pick a voice. A wrong guess is a voice in
    the wrong language, which is still better than the wrong language
    being read with the right accent.
    """
    text = str(text or "")
    if _TURKISH_CHARS.search(text):
        return "tr"
    if _TURKISH_WORDS.search(text):
        return "tr"
    return "en"


def _voice_for(specs: Sequence[Any], language: str = "") -> str:
    """The voice that should read this pack.

    The language of the pack is known before the text is read: it is
    written in the pack file. The text is only asked when the pack does
    not say, and then it is a guess.
    """
    if language:
        return VOICE_BY_LANGUAGE.get(language, VOICE_BY_LANGUAGE["tr"])
    if specs:
        stated = str(getattr(specs[0], "language", "") or "")
        if stated:
            return VOICE_BY_LANGUAGE.get(stated, VOICE_BY_LANGUAGE["tr"])
        voice = _voice_block(specs[0])
        if voice.get("language"):
            return VOICE_BY_LANGUAGE.get(str(voice["language"]), VOICE_BY_LANGUAGE["tr"])
    sample = " ".join(
        str(getattr(spec, "question", "") or "") + " " + str(getattr(spec, "answer", "") or "")
        for spec in specs
    )
    return VOICE_BY_LANGUAGE[detect_language(sample)]


def _voice_block(spec: Any) -> dict[str, Any]:
    """The pack's own spoken lines, if it has any."""
    raw = getattr(spec, "voice", None)
    return dict(raw) if isinstance(raw, dict) else {}


def build_plan(
    specs: Sequence[Any],
    total_s: float,
) -> NarrationPlan:
    """Lay out the spoken lines of a whole video.

    The renderer decides when each phase happens; this mirrors that
    decision so the words land on the right frame. The hook opens the
    video, every question is spoken when its card appears, every answer is
    spoken when it is revealed, and the CTA closes it.
    """
    if not specs:
        return NarrationPlan(lines=[], total_s=total_s)

    voice = _voice_block(specs[0])
    lines: list[NarrationLine] = []

    # --- the hook card, which opens the video ---
    hook_text = str(voice.get("hook") or getattr(specs[0], "hook", "") or "")
    if hook_text:
        spoken = to_speech(hook_text)
        if spoken:
            lines.append(
                NarrationLine(
                    start_s=0.0,
                    text=spoken,
                    kind="hook",
                    latest_end_s=float(getattr(specs[0], "hook_s", 1.5)) + 1.2,
                )
            )

    # --- one block per quiz ---
    cursor = 0.0
    last_reveal_start = 0.0
    for index, spec in enumerate(specs):
        hook_s = float(getattr(spec, "hook_s", 0.0)) if getattr(spec, "hook", "") else 0.0
        quiz_start = cursor + hook_s
        total_duration = float(spec.total_duration_s)

        # The question card is on screen from the first frame of the quiz.
        question_text = ""
        questions = voice.get("questions")
        if isinstance(questions, list) and index < len(questions):
            question_text = str(questions[index])
        if not question_text:
            question_text = str(getattr(spec, "question", "") or "")
        spoken = to_speech(question_text)
        if spoken:
            lines.append(
                NarrationLine(
                    start_s=quiz_start + 0.25,
                    text=spoken,
                    kind="question",
                    # The question may run while the orb hops; it must be
                    # finished before the countdown ends.
                    latest_end_s=quiz_start + total_duration - 0.2,
                )
            )

        # The answer card appears at the end of the countdown.
        hops = max(0, len(spec.nodes) - 1)
        reveal_start = (
            float(spec.intro_s)
            + hops * (float(spec.step_s) + float(spec.hold_s))
            + float(spec.hold_s)
            + float(spec.countdown_s)
        )
        last_reveal_start = quiz_start + reveal_start
        is_last = index == len(specs) - 1

        answer_text = ""
        answers = voice.get("answers")
        spoken_by_hand = False
        if isinstance(answers, list) and index < len(answers):
            answer_text = str(answers[index])
            spoken_by_hand = True
        if not answer_text:
            answer_text = str(getattr(spec, "answer", "") or "")
            subtitle = str(getattr(spec, "answer_subtitle", "") or "")
            if subtitle:
                answer_text = f"{answer_text}. {subtitle}"

        # The fact belongs to the answer, so it is spoken with it: one
        # sentence, said while the answer card is on the screen. A pack
        # that writes the line itself says exactly what it wants.
        if not spoken_by_hand:
            fact = str(getattr(spec, "fact", "") or "")
            facts = voice.get("facts")
            if isinstance(facts, list) and index < len(facts):
                fact = str(facts[index]) or fact
            if fact and not is_last:
                answer_text = f"{answer_text.rstrip(' .,!?:;-')}. {fact}"

        spoken = to_speech(answer_text)
        if spoken:
            lines.append(
                NarrationLine(
                    start_s=quiz_start + reveal_start,
                    text=spoken,
                    kind="answer",
                    latest_end_s=quiz_start + total_duration,
                )
            )

        cursor = quiz_start + total_duration

    # --- the call to action closes the video ---
    # It shares the last reveal window with the last answer, so the fact
    # of that final answer gives way: the question is worth more.
    # The call to action starts when the last answer is shown, so the
    # viewer is asked to comment once they know their score.
    cta_start = max(0.0, last_reveal_start)
    cta_text = str(voice.get("cta") or getattr(specs[-1], "cta", "") or "")
    spoken = to_speech(cta_text)
    if spoken:
        lines.append(
            NarrationLine(
                start_s=cta_start,
                text=spoken,
                kind="cta",
                # The call to action must be finished before the video
                # ends: a frozen last frame with a voice over it is not
                # something a viewer should meet.
                latest_end_s=total_s,
            )
        )

    return NarrationPlan(lines=lines, total_s=total_s)


def schedule(plan: NarrationPlan) -> list[NarrationLine]:
    """Push the lines apart so none of them talks over another.

    A line that cannot fit in its slot is dropped when it is optional and
    moved when it is not: the answer has to be heard.
    """
    # The moments are rounded before they are compared: two lines that
    # belong to the same frame must land on the same side of it, or a
    # rounding error decides which one is spoken first.
    ordered = sorted(
        plan.lines,
        key=lambda line: (round(line.start_s, 3), LINE_PRIORITY.get(line.kind, 9)),
    )
    placed: list[NarrationLine] = []
    cursor = 0.0
    for line in ordered:
        start = max(round(line.start_s, 3), cursor)
        end = start + line.duration_s
        if end > line.latest_end_s + OVERRUN_TOLERANCE_S:
            if line.optional:
                logger.info("Dropping the %s line, it does not fit.", line.kind)
                continue
            # A line that has to be heard may start a little earlier.
            start = max(0.0, line.latest_end_s - line.duration_s)
            end = start + line.duration_s
        placed.append(
            NarrationLine(
                start_s=start,
                text=line.text,
                kind=line.kind,
                latest_end_s=line.latest_end_s,
                optional=line.optional,
                duration_s=line.duration_s,
                path=line.path,
            )
        )
        cursor = end + LINE_GAP_S
    return placed


def _pick_voice(settings: Settings, specs: Sequence[Any]) -> str:
    """The voice that reads this pack, unless the settings insist on one."""
    chosen = _voice_for(specs)
    configured = str(getattr(settings, "tts_voice", "") or "")
    # A configured voice wins only when it fits the language of the pack.
    if configured.startswith(("tr-", "en-")) and configured[:2] == chosen:
        return configured
    return chosen


async def synthesize(
    plan: NarrationPlan,
    settings: Settings,
    workdir: Path,
) -> NarrationPlan:
    """Speak every line and remember how long it took.

    A failure here is not fatal: the caller renders the video without a
    voice rather than losing the upload.
    """
    workdir.mkdir(parents=True, exist_ok=True)
    for index, line in enumerate(plan.lines):
        target = workdir / f"voice_{index:02d}_{line.kind}.mp3"
        try:
            duration = await synthesize_speech(line.text, target, settings)
        except Exception as exc:  # noqa: BLE001 - a missing voice is not a failed upload
            logger.warning("Could not speak the %s line: %s", line.kind, exc)
            return NarrationPlan(lines=[], total_s=plan.total_s)
        plan.lines[index] = NarrationLine(
            start_s=line.start_s,
            text=line.text,
            kind=line.kind,
            latest_end_s=line.latest_end_s,
            optional=line.optional,
            duration_s=duration,
            path=target,
        )
    return plan


def build_track(
    plan: NarrationPlan,
    output_wav: Path,
    ffmpeg_binary: str,
) -> Path | None:
    """Mix the spoken lines into one track, each at its own moment.

    Returns ``None`` when there is nothing to mix.
    """
    spoken = [line for line in plan.lines if line.path and line.path.is_file()]
    if not spoken:
        return None

    output_wav.parent.mkdir(parents=True, exist_ok=True)
    inputs: list[str] = []
    filters: list[str] = []
    labels: list[str] = []
    for index, line in enumerate(spoken):
        inputs.extend(["-i", str(line.path)])
        delay_ms = int(round(line.start_s * 1000))
        filters.append(f"[{index}:a]adelay={delay_ms}|{delay_ms}[v{index}]")
        labels.append(f"[v{index}]")

    mix = (
        "".join(labels)
        + f"amix=inputs={len(labels)}:duration=longest:normalize=0:dropout_transition=0[mixed]"
    )
    cmd = [
        ffmpeg_binary,
        "-y",
        "-hide_banner",
        *inputs,
        "-filter_complex",
        ";".join(filters) + ";" + mix,
        "-map",
        "[mixed]",
        "-ar",
        "44100",
        "-ac",
        "1",
        str(output_wav),
    ]
    result = subprocess.run(cmd, capture_output=True, text=True)
    if result.returncode != 0 or not output_wav.is_file():
        logger.warning("Could not mix the narration: %s", result.stderr[-400:])
        return None
    return output_wav


def mux_onto_video(
    video_path: Path,
    voice_wav: Path,
    output_path: Path,
    ffmpeg_binary: str,
) -> Path | None:
    """Put the voice under the sound effects of the finished video.

    The effects are turned down rather than off: they carry the rhythm of
    the orb, they only have to sit behind the voice.
    """
    cmd = [
        ffmpeg_binary,
        "-y",
        "-hide_banner",
        "-i",
        str(video_path),
        "-i",
        str(voice_wav),
        "-filter_complex",
        (
            "[0:a]volume=0.45[bed];"
            "[1:a]volume=1.0[voice];"
            "[bed][voice]amix=inputs=2:duration=longest:normalize=0[out]"
        ),
        "-map",
        "0:v",
        "-map",
        "[out]",
        "-c:v",
        "copy",
        "-c:a",
        "aac",
        "-b:a",
        "192k",
        "-movflags",
        "+faststart",
        str(output_path),
    ]
    result = subprocess.run(cmd, capture_output=True, text=True)
    if result.returncode != 0 or not output_path.is_file():
        logger.warning("Could not add the voice to the video: %s", result.stderr[-400:])
        return None
    return output_path


def narrate_pack(
    specs: Sequence[Any],
    video_path: Path,
    settings: Settings,
    ffmpeg_binary: str,
    enabled: bool = True,
) -> Path:
    """Give the finished video a Turkish voice.

    The video is returned untouched when the voice cannot be produced: the
    upload matters more than the narration.
    """
    if not enabled:
        return video_path

    total_s = _probe_duration(video_path, ffmpeg_binary)
    if total_s <= 0:
        return video_path

    plan = build_plan(specs, total_s=total_s)
    if not plan.lines:
        _write_voice_report(video_path, narrated=False, failed=True, reason="no line to speak")
        return video_path

    # The pack decides the language, so an English pack is read by an
    # English voice and a Turkish pack by a Turkish one.
    chosen_voice = _pick_voice(settings, specs)
    if chosen_voice != getattr(settings, "tts_voice", ""):
        logger.info("The narration is read by %s.", chosen_voice)
        settings = replace(settings, tts_voice=chosen_voice)

    try:
        plan = asyncio.run(synthesize(plan, settings, Path(tempfile.mkdtemp(prefix="voice_"))))
    except Exception as exc:  # noqa: BLE001 - a missing voice is not a failed upload
        logger.warning("The narration could not be produced: %s", exc)
        _write_voice_report(video_path, narrated=False, failed=True, reason=str(exc))
        return video_path

    plan = NarrationPlan(lines=schedule(plan), total_s=plan.total_s)
    if not plan.lines:
        _write_voice_report(video_path, narrated=False, failed=True, reason="no line fit the video")
        return video_path

    with tempfile.TemporaryDirectory(prefix="voice_mix_") as tmp:
        wav = build_track(plan, Path(tmp) / "voice.wav", ffmpeg_binary)
        if wav is None:
            _write_voice_report(video_path, narrated=False, failed=True, reason="the voice track could not be built")
            return video_path
        voiced = mux_onto_video(video_path, wav, Path(tmp) / "voiced.mp4", ffmpeg_binary)
        if voiced is None:
            _write_voice_report(video_path, narrated=False, failed=True, reason="the voice could not be joined to the video")
            return video_path
        shutil.copyfile(voiced, video_path)

    _write_voice_report(
        video_path,
        narrated=True,
        failed=False,
        reason="",
        lines=[
            {"kind": line.kind, "start_s": round(line.start_s, 2), "duration_s": round(line.duration_s, 2), "text": line.text}
            for line in plan.lines
        ],
    )
    logger.info("The video now has a spoken narration.")
    return video_path


def _write_voice_report(
    video_path: Path,
    narrated: bool,
    failed: bool,
    reason: str,
    lines: list[dict[str, Any]] | None = None,
) -> None:
    """Write down what the voice did, next to the video.

    The quality gate reads this file to learn whether a pack that asked
    for a voice actually got one.
    """
    report = {
        "narrated": narrated,
        "failed": failed,
        "reason": reason,
        "lines": lines or [],
    }
    sidecar = video_path.with_suffix(".voice.json")
    try:
        sidecar.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    except OSError as exc:
        logger.warning("The voice report could not be written: %s", exc)


def _probe_duration(video_path: Path, ffmpeg_binary: str) -> float:
    """Length of the video in seconds, read from ffmpeg."""
    ffprobe = shutil.which("ffprobe")
    if ffprobe:
        cmd = [
            ffprobe,
            "-v",
            "error",
            "-show_entries",
            "format=duration",
            "-of",
            "default=noprint_wrappers=1:nokey=1",
            str(video_path),
        ]
        try:
            done = subprocess.run(cmd, capture_output=True, text=True, check=True)
            return float(done.stdout.strip())
        except (subprocess.SubprocessError, ValueError):
            pass

    cmd = [ffmpeg_binary, "-i", str(video_path)]
    done = subprocess.run(cmd, capture_output=True, text=True)
    match = re.search(r"Duration:\s*(\d+):(\d+):(\d+\.?\d*)", done.stderr)
    if not match:
        return 0.0
    hours, minutes, seconds = match.groups()
    return int(hours) * 3600 + int(minutes) * 60 + float(seconds)
