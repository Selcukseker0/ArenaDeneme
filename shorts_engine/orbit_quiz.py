"""Programmatic 'Orbit Quiz' (Tahmin Çemberi) Shorts generator — v3 Studio Edition.

Designed for maximum Shorts retention, comments, and 100% copyright safety:
- Copyright-safe custom striped shield/badge renderer (team/theme colors + stripes)
- Staggered entrance choreography in the first 0.6s (hook-ready for silent viewers)
- Subtle sine-wave breathing micro-motion so frames never feel static
- Radial spotlight background with subtle grid & blurred neon outer ring
- Fading comet trail along quadratic Bezier arcs
- Expanding ripple shockwaves & elastic pop on every stop
- Circular shrinking neon countdown ring
- Confetti burst + Answer + one-line surprising fact (boosts saves & replays)
- Optional per-node circular image/logo masking via JSON ``"image"`` field
"""

from __future__ import annotations

import argparse
import json
import logging
import math
import re
import random
import struct
import subprocess
import sys
import tempfile
import wave
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Literal, Sequence

from shorts_engine.services.quiz_voiceover import (
    fit_specs_to_voice,
    measured_durations,
    voice_fits,
)

from PIL import Image, ImageDraw, ImageFilter, ImageFont, ImageOps

from shorts_engine.config import resolve_ffmpeg_binary

logger = logging.getLogger(__name__)

StripeStyle = Literal["solid", "vertical", "horizontal", "diagonal"]

# Broadcast-style dark palette
BG_OUTER = (7, 10, 22)
BG_INNER = (22, 36, 72)
GRID_COLOR = (60, 84, 138, 28)
RING_BASE = (76, 102, 160, 125)
GOLD = (255, 214, 70)
GOLD_BRIGHT = (255, 245, 180)
GOLD_GLOW = (255, 160, 24)
TEXT_WHITE = (248, 250, 255)
TEXT_MUTED = (182, 196, 228)
ACCENT_DEFAULT = (96, 165, 250)


@dataclass(frozen=True)
class OrbitNode:
    """Single stop/clue placed around the circle."""

    label: str
    sublabel: str = ""
    color: tuple[int, int, int] = ACCENT_DEFAULT
    color2: tuple[int, int, int] | None = None
    stripe: StripeStyle = "solid"
    image_path: Path | None = None


@dataclass(frozen=True)
class OrbitQuizSpec:
    """Complete specification for one Orbit Quiz video."""

    title: str
    question: str
    answer: str
    answer_subtitle: str = ""
    fact: str = ""
    series: str = ""
    difficulty: str = "7/10"
    cta: str = "Kaçıncı adımda bildin? Yoruma yaz!"
    hook: str = ""
    hook_s: float = 1.5
    # The pack's own spoken lines. Text that reads well on a screen can
    # read badly out loud, so a pack may say exactly what should be said.
    voice: dict[str, object] = field(default_factory=dict)
    # The language of the pack, used to pick the voice that reads it.
    language: str = ""
    nodes: list[OrbitNode] = field(default_factory=list)
    width: int = 1080
    height: int = 1920
    fps: int = 30
    intro_s: float = 1.0
    step_s: float = 1.35
    hold_s: float = 0.35
    countdown_s: float = 3.0
    reveal_s: float = 3.8

    @property
    def total_duration_s(self) -> float:
        hops = max(0, len(self.nodes) - 1)
        return (
            self.intro_s
            + hops * (self.step_s + self.hold_s)
            + self.hold_s
            + self.countdown_s
            + self.reveal_s
        )


@dataclass(frozen=True)
class _ConfettiPiece:
    angle: float
    speed: float
    size: float
    color: tuple[int, int, int]
    drift: float


def _parse_hex_color(raw: str | Sequence[int] | None) -> tuple[int, int, int]:
    if raw is None:
        return ACCENT_DEFAULT
    if isinstance(raw, (list, tuple)) and len(raw) == 3:
        return (int(raw[0]), int(raw[1]), int(raw[2]))
    s = str(raw).strip().lstrip("#")
    if len(s) == 6:
        return (int(s[0:2], 16), int(s[2:4], 16), int(s[4:6], 16))
    return ACCENT_DEFAULT


def _clean_series(series: str) -> str:
    """Drop the archive counter from a series label.

    ``FUTBOL #1`` tells a cold viewer nothing and reads like a folder
    name; ``FUTBOL`` tells them what they are about to watch. The counter
    is kept by the caller, which shows it as ``FUTBOL - 1/3``.
    """
    return re.sub(r"\s*#\s*\d+\s*$", "", str(series)).strip()


def _spec_from_dict(data: dict[str, object], base_dir: Path) -> OrbitQuizSpec:
    raw_nodes = data["nodes"]
    if not isinstance(raw_nodes, list):
        raise ValueError("'nodes' must be a list.")
    nodes: list[OrbitNode] = []
    for n in raw_nodes:
        raw_img = n.get("image")
        img_path: Path | None = None
        if raw_img:
            candidate = Path(str(raw_img))
            img_path = candidate if candidate.is_absolute() else (base_dir / candidate)
        stripe_raw = str(n.get("stripe", "solid")).strip().lower()
        stripe: StripeStyle = (
            stripe_raw if stripe_raw in {"solid", "vertical", "horizontal", "diagonal"} else "solid"
        )  # type: ignore[assignment]
        nodes.append(
            OrbitNode(
                label=str(n["label"]),
                sublabel=str(n.get("sublabel", "")),
                color=_parse_hex_color(n.get("color")),
                color2=_parse_hex_color(n["color2"]) if n.get("color2") else None,
                stripe=stripe,
                image_path=img_path,
            )
        )
    if len(nodes) < 2:
        raise ValueError("An orbit quiz needs at least 2 nodes.")
    return OrbitQuizSpec(
        title=str(data.get("title", "TAHMİN ET")),
        question=str(data.get("question", "Bu kim?")),
        answer=str(data["answer"]),
        answer_subtitle=str(data.get("answer_subtitle", "")),
        fact=str(data.get("fact", "")),
        series=_clean_series(str(data.get("series", ""))),
        language=str(data.get("language", "") or ""),
        difficulty=str(data.get("difficulty", "7/10")),
        cta=str(data.get("cta", "Kaçıncı adımda bildin? Yoruma yaz!")),
        hook=str(data.get("hook", "")),
        hook_s=float(data.get("hook_s", 1.5)),
        voice=dict(data.get("voice") or {}) if isinstance(data.get("voice"), dict) else {},
        nodes=nodes,
        fps=int(data.get("fps", 30)),
        intro_s=float(data.get("intro_s", 1.0)),
        step_s=float(data.get("step_s", 1.35)),
        hold_s=float(data.get("hold_s", 0.35)),
        countdown_s=float(data.get("countdown_s", 3.0)),
        reveal_s=float(data.get("reveal_s", 3.8)),
    )


def load_quiz_spec(path: Path) -> OrbitQuizSpec:
    """Load a single ``OrbitQuizSpec`` from a JSON file."""
    data = json.loads(path.read_text(encoding="utf-8"))
    if "quizzes" in data:
        return load_quiz_specs(path)[0]
    return _spec_from_dict(data, path.resolve().parent)


def load_quiz_specs(path: Path) -> list[OrbitQuizSpec]:
    """Load one or more ``OrbitQuizSpec`` items from a JSON file.

    Supports both single-quiz JSON and multi-question packs using a
    top-level ``"quizzes": [...]`` array.
    """
    data = json.loads(path.read_text(encoding="utf-8"))
    base_dir = path.resolve().parent
    if "quizzes" not in data:
        return [_spec_from_dict(data, base_dir)]

    defaults: dict[str, object] = {
        k: data[k]
        for k in (
            "fps",
            "series",
            "cta",
            "intro_s",
            "step_s",
            "hold_s",
            "countdown_s",
            "reveal_s",
            "hook_s",
            "voice",
            "language",
        )
        if k in data
    }
    # A pack that does not say which language it is in tells it by the
    # folder it sits in: "packs/en" holds the English packs.
    if "language" not in defaults:
        folder = base_dir.name.lower()
        if folder in {"en", "eng", "english"}:
            defaults["language"] = "en"
        elif folder in {"tr", "turkish"}:
            defaults["language"] = "tr"
    specs: list[OrbitQuizSpec] = []
    for idx, item in enumerate(data["quizzes"], start=1):
        merged = {**defaults, **item}
        if "series" not in item and data.get("series"):
            # The label names the subject, nothing else. The archive
            # number ("FUTBOL #9") is a file name, and a counter would
            # count the questions inside this very clip, which tells a
            # viewer nothing.
            merged["series"] = _clean_series(str(data["series"]))
        # The pack-level hook only opens the FIRST clip: it is the scroll-stopper
        # for a cold viewer. Later clips fall back to their own question.
        if idx == 1 and "hook" not in item and data.get("hook"):
            merged["hook"] = data["hook"]
        specs.append(_spec_from_dict(merged, base_dir))
    if not specs:
        raise ValueError("'quizzes' list must not be empty.")
    return specs


def _load_font(size: int, bold: bool = True) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    candidates: list[str] = []
    if bold:
        candidates.extend(
            [
                "C:/Windows/Fonts/segoeuib.ttf",
                "C:/Windows/Fonts/arialbd.ttf",
                "C:/Windows/Fonts/calibrib.ttf",
                "C:/Windows/Fonts/impact.ttf",
                "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
                "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
            ]
        )
    else:
        candidates.extend(
            [
                "C:/Windows/Fonts/segoeui.ttf",
                "C:/Windows/Fonts/arial.ttf",
                "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
                "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
            ]
        )
    for fp in candidates:
        if Path(fp).is_file():
            try:
                return ImageFont.truetype(fp, size=size)
            except OSError:
                continue
    return ImageFont.load_default()


def _ease_in_out_cubic(t: float) -> float:
    t = max(0.0, min(1.0, t))
    return 4 * t * t * t if t < 0.5 else 1 - ((-2 * t + 2) ** 3) / 2


def _ease_out_cubic(t: float) -> float:
    t = max(0.0, min(1.0, t))
    return 1 - (1 - t) ** 3


def _ease_out_back(t: float) -> float:
    t = max(0.0, min(1.0, t))
    c1 = 1.70158
    c3 = c1 + 1.0
    return 1 + c3 * ((t - 1) ** 3) + c1 * ((t - 1) ** 2)


def _make_background(width: int, height: int, cx: float, cy: float, radius: float) -> Image.Image:
    """Pre-render a cinematic radial spotlight background with subtle grid & orbit glow."""
    bg = Image.new("RGBA", (width, height), (*BG_OUTER, 255))

    spot = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    sd = ImageDraw.Draw(spot)
    for step in range(8, 0, -1):
        r = radius * (0.48 + step * 0.22)
        alpha = int(28 + (8 - step) * 8)
        sd.ellipse((cx - r, cy - r, cx + r, cy + r), fill=(*BG_INNER, alpha))
    spot = spot.filter(ImageFilter.GaussianBlur(radius=65))
    bg = Image.alpha_composite(bg, spot)

    grid = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    gd = ImageDraw.Draw(grid)
    spacing = 54
    for gx in range(0, width, spacing):
        for gy in range(0, height, spacing):
            gd.ellipse((gx - 1, gy - 1, gx + 1, gy + 1), fill=GRID_COLOR)
    bg = Image.alpha_composite(bg, grid)

    ring_glow = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    rgd = ImageDraw.Draw(ring_glow)
    rgd.ellipse(
        (cx - radius, cy - radius, cx + radius, cy + radius),
        outline=(110, 155, 255, 115),
        width=12,
    )
    ring_glow = ring_glow.filter(ImageFilter.GaussianBlur(radius=14))
    bg = Image.alpha_composite(bg, ring_glow)

    rd = ImageDraw.Draw(bg)
    rd.ellipse(
        (cx - radius, cy - radius, cx + radius, cy + radius),
        outline=RING_BASE,
        width=3,
    )
    inner_r = radius * 0.62
    rd.ellipse(
        (cx - inner_r, cy - inner_r, cx + inner_r, cy + inner_r),
        outline=(72, 96, 150, 52),
        width=2,
    )
    return bg


def _make_striped_badge(node: OrbitNode, diameter: int) -> Image.Image:
    """Create a copyright-safe circular kit/theme badge using node colors & stripes."""
    badge = Image.new("RGBA", (diameter, diameter), (*node.color, 255))
    if node.color2 is not None and node.stripe != "solid":
        bd = ImageDraw.Draw(badge)
        if node.stripe == "vertical":
            w_stripe = max(12, diameter // 5)
            for x in range(0, diameter, w_stripe * 2):
                bd.rectangle((x, 0, x + w_stripe, diameter), fill=(*node.color2, 235))
        elif node.stripe == "horizontal":
            h_stripe = max(12, diameter // 5)
            for y in range(0, diameter, h_stripe * 2):
                bd.rectangle((0, y, diameter, y + h_stripe), fill=(*node.color2, 235))
        elif node.stripe == "diagonal":
            step = max(22, diameter // 4)
            for offset in range(-diameter, diameter * 2, step * 2):
                bd.polygon(
                    [
                        (offset, 0),
                        (offset + step, 0),
                        (offset + step - diameter, diameter),
                        (offset - diameter, diameter),
                    ],
                    fill=(*node.color2, 225),
                )

    # Subtle dark scrim for crisp label readability
    scrim = Image.new("RGBA", (diameter, diameter), (8, 12, 24, 92))
    badge = Image.alpha_composite(badge, scrim)

    mask = Image.new("L", (diameter, diameter), 0)
    ImageDraw.Draw(mask).ellipse((0, 0, diameter, diameter), fill=255)
    out = Image.new("RGBA", (diameter, diameter), (0, 0, 0, 0))
    out.paste(badge, (0, 0), mask)
    return out


def _prepare_node_image(image_path: Path | None, diameter: int) -> Image.Image | None:
    if image_path is None or not image_path.is_file():
        return None
    try:
        with Image.open(image_path) as raw:
            img = ImageOps.fit(raw.convert("RGBA"), (diameter, diameter), Image.Resampling.LANCZOS)
        mask = Image.new("L", (diameter, diameter), 0)
        ImageDraw.Draw(mask).ellipse((0, 0, diameter, diameter), fill=255)
        out = Image.new("RGBA", (diameter, diameter), (0, 0, 0, 0))
        out.paste(img, (0, 0), mask)
        return out
    except OSError:
        logger.warning("Could not load node image: %s", image_path)
        return None


def _node_positions(
    count: int,
    cx: float,
    cy: float,
    radius: float,
) -> list[tuple[float, float]]:
    positions: list[tuple[float, float]] = []
    for i in range(count):
        angle = -math.pi / 2 + (2 * math.pi * i) / count
        positions.append((cx + math.cos(angle) * radius, cy + math.sin(angle) * radius))
    return positions


def _quad_bezier(
    p0: tuple[float, float],
    p1: tuple[float, float],
    p2: tuple[float, float],
    t: float,
) -> tuple[float, float]:
    u = 1.0 - t
    return (
        u * u * p0[0] + 2 * u * t * p1[0] + t * t * p2[0],
        u * u * p0[1] + 2 * u * t * p1[1] + t * t * p2[1],
    )


def _control_point(
    p0: tuple[float, float],
    p2: tuple[float, float],
    cx: float,
    cy: float,
    pull: float = 0.34,
) -> tuple[float, float]:
    mx = (p0[0] + p2[0]) / 2.0
    my = (p0[1] + p2[1]) / 2.0
    return (mx + (cx - mx) * pull, my + (cy - my) * pull)


def _make_confetti(count: int = 80, seed: int = 42) -> list[_ConfettiPiece]:
    rng = random.Random(seed)
    palette = [
        (255, 214, 70),
        (56, 189, 248),
        (244, 114, 182),
        (74, 222, 128),
        (251, 146, 60),
        (255, 255, 255),
    ]
    return [
        _ConfettiPiece(
            angle=rng.uniform(0, 2 * math.pi),
            speed=rng.uniform(220, 620),
            size=rng.uniform(8, 16),
            color=rng.choice(palette),
            drift=rng.uniform(-45, 45),
        )
        for _ in range(count)
    ]


def _mix_tone(
    samples: list[float],
    sample_rate: int,
    start_s: float,
    duration_s: float,
    freq_start: float,
    freq_end: float,
    volume: float = 0.25,
) -> None:
    start_idx = max(0, int(start_s * sample_rate))
    count = int(duration_s * sample_rate)
    end_idx = min(len(samples), start_idx + count)
    for i in range(start_idx, end_idx):
        local = (i - start_idx) / max(1, count)
        freq = freq_start + (freq_end - freq_start) * local
        env = math.sin(math.pi * local) ** 0.7
        t = (i - start_idx) / sample_rate
        samples[i] += math.sin(2.0 * math.pi * freq * t) * env * volume


def generate_sfx_wav(spec: OrbitQuizSpec, output_wav: Path, sample_rate: int = 44100) -> Path:
    """Synthesize pop, countdown tick, and reveal chime SFX to a WAV file."""
    hook_s = spec.hook_s if spec.hook else 0.0
    total_samples = max(1, int((spec.total_duration_s + hook_s) * sample_rate))
    samples = [0.0] * total_samples

    # All SFX are offset by the hook card length so they stay in sync with the
    # visuals, and the audio track must cover the full video length.
    t = hook_s + spec.intro_s
    _mix_tone(samples, sample_rate, max(0.05, t - 0.1), 0.12, 320, 620, 0.22)
    for _ in range(len(spec.nodes) - 1):
        t += spec.step_s
        _mix_tone(samples, sample_rate, t, 0.11, 260, 580, 0.24)
        t += spec.hold_s

    countdown_start = t + spec.hold_s
    for sec in range(int(math.ceil(spec.countdown_s))):
        _mix_tone(samples, sample_rate, countdown_start + sec, 0.08, 920, 740, 0.20)

    reveal_start = countdown_start + spec.countdown_s
    for freq in (523.25, 659.25, 783.99, 1046.5):
        _mix_tone(samples, sample_rate, reveal_start, 0.75, freq, freq, 0.14)

    output_wav.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(output_wav), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        frames = bytearray()
        for s in samples:
            clamped = max(-1.0, min(1.0, s))
            frames.extend(struct.pack("<h", int(clamped * 32767)))
        wf.writeframes(frames)
    return output_wav


def _draw_glowing_orb(draw: ImageDraw.ImageDraw, ox: float, oy: float, r: float = 18.0) -> None:
    """Draw a layered neon orb with soft outer bloom."""
    for mult, alpha in ((3.1, 30), (2.25, 65), (1.55, 130)):
        rr = r * mult
        draw.ellipse((ox - rr, oy - rr, ox + rr, oy + rr), fill=(*GOLD_GLOW, alpha))
    draw.ellipse((ox - r, oy - r, ox + r, oy + r), fill=(*GOLD, 255))
    core = r * 0.52
    draw.ellipse((ox - core, oy - core, ox + core, oy + core), fill=(*GOLD_BRIGHT, 255))


def _ink_for(colour: Sequence[int]) -> tuple[tuple[int, int, int], tuple[int, int, int]]:
    """The ink and the edge to write a badge label with.

    White is the house style, and it works on every dark badge. On a pale
    badge it disappears, so the ink turns dark instead. The edge is
    always the other one: a badge that is striped black and white has
    to carry a label that reads on both halves.
    """
    red, green, blue = (int(channel) for channel in colour[:3])
    brightness = (0.299 * red + 0.587 * green + 0.114 * blue) / 255
    if brightness > 0.72:
        return (12, 18, 32), (238, 244, 255)
    return TEXT_WHITE, (10, 16, 30)


def _draw_text_with_shadow(
    draw: ImageDraw.ImageDraw,
    xy: tuple[float, float],
    text: str,
    font: ImageFont.FreeTypeFont | ImageFont.ImageFont,
    fill: tuple[int, int, int] | tuple[int, int, int, int],
    anchor: str = "mm",
    shadow_offset: int = 3,
    stroke: tuple[int, int, int] | None = None,
    stroke_width: int = 0,
) -> None:
    draw.text(
        (xy[0] + shadow_offset, xy[1] + shadow_offset),
        text,
        font=font,
        fill=(0, 0, 0, 175),
        anchor=anchor,
    )
    draw.text(
        xy,
        text,
        font=font,
        fill=fill,
        anchor=anchor,
        stroke_width=stroke_width,
        stroke_fill=stroke,
    )


def _render_hook_card(
    spec: OrbitQuizSpec,
    w: int,
    h: int,
    fps: int,
    t: float,
) -> Image.Image:
    """Render the full-screen hook card shown during the first seconds.

    Shorts viewers decide within ~1 second whether to keep watching. The hook
    card leads with the biggest, most legible text in the whole video so the
    feed autoplay stops on a readable frame instead of a dark transition.
    """
    dur = max(0.01, spec.hook_s)
    # Scale-in over the first 0.35 s, hold, then fade out over the last 0.3 s.
    appear = min(1.0, t / 0.35)
    ease = 1 - (1 - appear) ** 3
    fade = 1.0 if t < dur - 0.3 else max(0.0, (dur - t) / 0.3)

    # Work on RGB so stripes/glow can be blended instead of pasted.
    img = Image.new("RGB", (w, h), (9, 13, 28))
    glow = Image.new("L", (w, h), 0)
    gd = ImageDraw.Draw(glow)
    gd.ellipse(
        (w / 2 - w * 0.8, h * 0.10, w / 2 + w * 0.8, h * 0.10 + w * 1.5),
        fill=int(70 * fade),
    )
    glow = glow.filter(ImageFilter.GaussianBlur(radius=130))
    img = Image.composite(Image.new("RGB", (w, h), (150, 92, 26)), img, glow)

    # Accent stripes for motion energy (subtle, blended over the base).
    stripe_layer = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    sd = ImageDraw.Draw(stripe_layer)
    for i in range(-2, 14):
        x = int(i * 120 + (1 - ease) * 160)
        sd.polygon(
            [(x, h), (x + 40, h), (x + 40 + 300, 0), (x + 300, 0)],
            fill=(255, 255, 255, 14),
        )
    img = Image.alpha_composite(img.convert("RGBA"), stripe_layer).convert("RGB")
    draw = ImageDraw.Draw(img, "RGBA")

    # The question: the biggest element on screen.
    headline = spec.hook or spec.question

    # Category label (e.g. "BU MARKA HANGİSİ?").
    label_font = _load_font(44, bold=True)
    _draw_text_with_shadow(
        draw,
        (w / 2, int(h * 0.17)),
        spec.title.upper(),
        label_font,
        (*TEXT_MUTED, int(235 * fade * ease)),
        shadow_offset=3,
    )

    # "3 / 3" promise badge. It is dropped when the hook already announces
    # the score ("... KAÇ/3 TANIYORSUN?"), because repeating it looks broken
    # and pushes the headline down.
    hook_upper = headline.upper()
    shows_score = ("KAÇ/3" in hook_upper) or ("3/3" in hook_upper)
    if not shows_score:
        badge_font = _load_font(62, bold=True)
        badge_txt = "3 / 3"
        bw = int(draw.textlength(badge_txt, font=badge_font))
        by = int(h * 0.28)
        draw.rounded_rectangle(
            (w / 2 - bw // 2 - 52, by, w / 2 + bw // 2 + 52, by + 120),
            radius=60,
            fill=(*GOLD, int(255 * fade * ease)),
        )
        draw.text(
            (w / 2, by + 60),
            badge_txt,
            font=badge_font,
            fill=(7, 10, 22),
            anchor="mm",
        )

    q_font = _load_font(84, bold=True)
    q_lines = _wrap_for_draw(draw, headline, q_font, w - 150)
    while len(q_lines) > 3:
        q_font = _load_font(int(q_font.size * 0.86), bold=True)
        q_lines = _wrap_for_draw(draw, headline, q_font, w - 150)
    line_h = int(q_font.size * 1.14)
    block_h = line_h * len(q_lines)
    headline_center = int(h * 0.49) if shows_score else int(h * 0.53)
    qy = headline_center - block_h // 2 + line_h // 2
    for i, line in enumerate(q_lines):
        alpha = int(255 * fade * ease)
        # Alternate gold/white for rhythm.
        colour = GOLD_BRIGHT if i % 2 == 0 else TEXT_WHITE
        _draw_text_with_shadow(
            draw,
            (w / 2, qy + i * line_h),
            line,
            q_font,
            (*colour, alpha),
            shadow_offset=5,
        )

    # Difficulty chip.
    diff_font = _load_font(34, bold=True)
    diff_txt = f"ZORLUK {spec.difficulty}" if spec.difficulty else ""
    if diff_txt:
        dw = int(draw.textlength(diff_txt, font=diff_font))
        dy = headline_center + block_h // 2 + 76
        draw.rounded_rectangle(
            (w / 2 - dw // 2 - 32, dy - 38, w / 2 + dw // 2 + 32, dy + 38),
            radius=38,
            fill=(32, 46, 86, int(235 * fade * ease)),
            outline=(*GOLD, int(220 * fade * ease)),
            width=3,
        )
        draw.text(
            (w / 2, dy),
            diff_txt,
            font=diff_font,
            fill=(*GOLD, int(255 * fade * ease)),
            anchor="mm",
        )

    # Bottom swipe hint.
    hint_font = _load_font(36, bold=True)
    hint = "İZLE - SONUÇU GÖR"
    _draw_text_with_shadow(
        draw,
        (w / 2, h - 250),
        hint,
        hint_font,
        (*GOLD, int(220 * fade * ease)),
        shadow_offset=3,
    )

    return img.convert("RGB")


def _wrap_for_draw(
    draw: ImageDraw.ImageDraw,
    text: str,
    font: ImageFont.FreeTypeFont | ImageFont.ImageFont,
    max_w: int,
) -> list[str]:
    """Word wrap helper for the hook card (mirrors ``graphics.wrap_text``)."""
    words = text.split()
    if not words:
        return [""]
    lines: list[str] = []
    cur = ""
    for word in words:
        probe = f"{cur} {word}".strip()
        if draw.textlength(probe, font=font) <= max_w or not cur:
            cur = probe
        else:
            lines.append(cur)
            cur = word
    if cur:
        lines.append(cur)
    return lines or [""]


# The extra time every answer stays on the screen. It is what the
# voice needs to say the answer.
REVEAL_SLACK_S = 2.0

# The longest a quiz may be. A short that runs longer is not a short.
MAX_VIDEO_S = 52.0

# The extra time the last answer stays on the screen, so that the call
# to action is said before the video ends.
CTA_SLOT_S = 2.6


def _question_label(specs: Sequence[OrbitQuizSpec], index: int) -> str:
    """The line at the bottom while a question is open.

    It tells the viewer how far along they are, which is a reason to
    keep watching.
    """
    total = len(specs)
    if total <= 1:
        return ""
    return f"SORU {index + 1}/{total}"


def render_orbit_quiz(
    spec: OrbitQuizSpec,
    output_path: Path,
    ffmpeg_binary: str | None = None,
    question_label: str = "",
    is_last: bool = True,
) -> Path:
    """Render a v3 Studio Edition Orbit Quiz MP4 video using Pillow + FFmpeg.

    ``question_label`` is the line that sits at the bottom while the
    question is on screen, such as ``SORU 2/3``. The call to action
    takes that place only once the answer is known, and only in the last
    question: a viewer is asked to comment after they have a score, not
    before.
    """
    ffmpeg_bin = ffmpeg_binary or resolve_ffmpeg_binary()
    output_path.parent.mkdir(parents=True, exist_ok=True)

    w, h, fps = spec.width, spec.height, spec.fps
    cx, cy = w / 2.0, h * 0.51
    radius = min(w, h) * 0.34
    n_count = len(spec.nodes)
    # Dynamically scale node radius & fonts so 6–12+ nodes never overlap.
    chord = 2.0 * radius * math.sin(math.pi / max(2, n_count))
    node_radius = max(44, min(92, int(chord * 0.42)))
    badge_diameter = int(node_radius * 2)
    scale_ratio = node_radius / 92.0

    bg_base = _make_background(w, h, cx, cy, radius)
    positions = _node_positions(n_count, cx, cy, radius)
    node_badges = [_make_striped_badge(n, badge_diameter) for n in spec.nodes]
    node_images = [_prepare_node_image(n.image_path, int(node_radius * 1.88)) for n in spec.nodes]
    confetti = _make_confetti()

    font_series = _load_font(24, bold=True)
    font_badge = _load_font(26, bold=True)
    font_title = _load_font(56, bold=True)
    font_question = _load_font(38, bold=False)
    font_node = _load_font(max(16, int(30 * scale_ratio)), bold=True)
    font_sub = _load_font(max(13, int(23 * scale_ratio)), bold=False)
    font_countdown = _load_font(168, bold=True)
    font_answer = _load_font(66, bold=True)
    font_answer_sub = _load_font(34, bold=False)
    font_fact = _load_font(28, bold=True)
    font_cta = _load_font(34, bold=True)

    hops = max(0, len(spec.nodes) - 1)
    hop_starts: list[float] = []
    node_arrival_times: list[float] = [0.0]
    cursor = spec.intro_s
    for _ in range(hops):
        hop_starts.append(cursor)
        node_arrival_times.append(cursor + spec.step_s)
        cursor += spec.step_s + spec.hold_s
    countdown_start = cursor + spec.hold_s
    reveal_start = countdown_start + spec.countdown_s
    hook_s = spec.hook_s if spec.hook else 0.0
    total_frames = max(1, int(round((spec.total_duration_s + hook_s) * fps)))

    with tempfile.TemporaryDirectory() as tmp:
        sfx_wav = generate_sfx_wav(spec, Path(tmp) / "sfx.wav")
        cmd = [
            ffmpeg_bin,
            "-y",
            "-hide_banner",
            "-f",
            "rawvideo",
            "-vcodec",
            "rawvideo",
            "-pix_fmt",
            "rgb24",
            "-s",
            f"{w}x{h}",
            "-r",
            str(fps),
            "-i",
            "-",
            "-i",
            str(sfx_wav),
            "-c:v",
            "libx264",
            "-preset",
            "medium",
            "-crf",
            "19",
            "-pix_fmt",
            "yuv420p",
            "-c:a",
            "aac",
            "-b:a",
            "192k",
            "-shortest",
            "-movflags",
            "+faststart",
            str(output_path),
        ]

        proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stderr=subprocess.PIPE)
        assert proc.stdin is not None

        for frame_idx in range(total_frames):
            t_abs = frame_idx / fps

            # Hook card occupies the first seconds of the video.
            if hook_s > 0 and t_abs < hook_s:
                hook_frame = _render_hook_card(spec, w, h, fps, t_abs)
                proc.stdin.write(hook_frame.tobytes())
                continue

            t = t_abs - hook_s
            frame = bg_base.copy()
            overlay = Image.new("RGBA", (w, h), (0, 0, 0, 0))
            draw = ImageDraw.Draw(overlay)

            # Staggered entrance offsets (in seconds)
            y_badge = 114 - (1 - _ease_out_cubic(min(1.0, t / 0.35))) * 30
            y_title = 216 - (1 - _ease_out_cubic(min(1.0, max(0.0, t - 0.08) / 0.4))) * 32
            y_question = 286 - (1 - _ease_out_cubic(min(1.0, max(0.0, t - 0.16) / 0.4))) * 26

            # Top pills: optional series + difficulty
            pill_y = y_badge
            if spec.series:
                draw.rounded_rectangle(
                    (w / 2 - 360, pill_y - 24, w / 2 - 18, pill_y + 24),
                    radius=24,
                    fill=(28, 42, 78, 225),
                    outline=(120, 155, 235, 200),
                    width=2,
                )
                draw.text(
                    (w / 2 - 189, pill_y),
                    spec.series,
                    font=font_series,
                    fill=TEXT_WHITE,
                    anchor="mm",
                )
                draw.rounded_rectangle(
                    (w / 2 + 18, pill_y - 24, w / 2 + 340, pill_y + 24),
                    radius=24,
                    fill=(32, 46, 86, 225),
                    outline=(*GOLD, 235),
                    width=3,
                )
                draw.text(
                    (w / 2 + 179, pill_y),
                    f"ZORLUK: {spec.difficulty}",
                    font=font_badge,
                    fill=GOLD,
                    anchor="mm",
                )
            else:
                draw.rounded_rectangle(
                    (w / 2 - 165, pill_y - 24, w / 2 + 165, pill_y + 24),
                    radius=24,
                    fill=(32, 46, 86, 225),
                    outline=(*GOLD, 235),
                    width=3,
                )
                draw.text(
                    (w / 2, pill_y),
                    f"ZORLUK: {spec.difficulty}",
                    font=font_badge,
                    fill=GOLD,
                    anchor="mm",
                )

            _draw_text_with_shadow(draw, (w / 2, y_title), spec.title, font_title, TEXT_WHITE)
            _draw_text_with_shadow(draw, (w / 2, y_question), spec.question, font_question, TEXT_MUTED, shadow_offset=2)

            # Active paths, comet trail, and orb position
            visited_up_to = 0
            orb_pos: tuple[float, float] | None = positions[0]
            trail_pts: list[tuple[float, float]] = []

            if t >= spec.intro_s and hops > 0:
                all_hops_done = True
                for i, start_t in enumerate(hop_starts):
                    end_t = start_t + spec.step_s
                    ctrl = _control_point(positions[i], positions[i + 1], cx, cy)
                    if t >= end_t:
                        visited_up_to = i + 1
                        pts = [
                            _quad_bezier(positions[i], ctrl, positions[i + 1], k / 36)
                            for k in range(37)
                        ]
                        draw.line(pts, fill=(*GOLD_GLOW, 80), width=18)
                        draw.line(pts, fill=(*GOLD, 240), width=7)
                        orb_pos = positions[i + 1]
                    elif t >= start_t:
                        all_hops_done = False
                        prog = _ease_in_out_cubic((t - start_t) / spec.step_s)
                        steps = max(2, int(prog * 36))
                        pts = [
                            _quad_bezier(positions[i], ctrl, positions[i + 1], k / 36)
                            for k in range(steps + 1)
                        ]
                        draw.line(pts, fill=(*GOLD_GLOW, 75), width=18)
                        draw.line(pts, fill=(*GOLD, 240), width=7)
                        orb_pos = _quad_bezier(positions[i], ctrl, positions[i + 1], prog)
                        for k in range(1, 14):
                            tp = max(0.0, prog - k * 0.026)
                            trail_pts.append(_quad_bezier(positions[i], ctrl, positions[i + 1], tp))
                        break
                    else:
                        all_hops_done = False
                        break

                # After the final node, smoothly glide the orb to the center
                # so it never covers the last team's badge.
                if all_hops_done and t < countdown_start:
                    last_pos = positions[-1]
                    center_start = max(
                        hop_starts[-1] + spec.step_s,
                        countdown_start - spec.hold_s,
                    )
                    dur = max(0.01, countdown_start - center_start)
                    cp = _ease_in_out_cubic((t - center_start) / dur)
                    orb_pos = (
                        last_pos[0] + (cx - last_pos[0]) * cp,
                        last_pos[1] + (cy - last_pos[1]) * cp,
                    )
                    trail_pts = [
                        (
                            last_pos[0] + (cx - last_pos[0]) * max(0.0, cp - k * 0.03),
                            last_pos[1] + (cy - last_pos[1]) * max(0.0, cp - k * 0.03),
                        )
                        for k in range(1, 10)
                    ]
                elif all_hops_done and t >= countdown_start:
                    orb_pos = None
                    trail_pts = []

            # Ripple shockwave when orb lands on each node
            for idx, arr_t in enumerate(node_arrival_times):
                dt = t - arr_t
                if 0.0 <= dt <= 0.65 and idx <= visited_up_to:
                    nx, ny = positions[idx]
                    rp = dt / 0.65
                    rr = node_radius * (1.0 + rp * 0.88)
                    alpha = int(205 * (1.0 - rp))
                    draw.ellipse(
                        (nx - rr, ny - rr, nx + rr, ny + rr),
                        outline=(*GOLD, alpha),
                        width=max(2, int(8 * (1.0 - rp))),
                    )

            # Nodes around the circle with breathing micro-motion & striped badges
            for idx, (node, (nx, ny)) in enumerate(zip(spec.nodes, positions)):
                is_active = idx <= visited_up_to
                arr_t = node_arrival_times[idx]
                breathe = 1.0 + 0.018 * math.sin(t * 2.8 + idx * 0.9)
                pop_scale = breathe
                if is_active and 0.0 <= (t - arr_t) <= 0.35:
                    pop_scale = 0.84 + 0.28 * _ease_out_back((t - arr_t) / 0.35)
                elif is_active and idx == visited_up_to and t < reveal_start:
                    pop_scale = 1.08 * breathe

                nr = node_radius * pop_scale
                if is_active:
                    gr = nr * 1.28
                    draw.ellipse((nx - gr, ny - gr, nx + gr, ny + gr), fill=(*node.color, 55))
                    badge_img = node_images[idx] or node_badges[idx]
                    d = max(1, int(nr * 2))
                    resized = badge_img.resize((d, d), Image.Resampling.LANCZOS)
                    overlay.alpha_composite(resized, (int(nx - d / 2), int(ny - d / 2)))
                    draw.ellipse(
                        (nx - nr, ny - nr, nx + nr, ny + nr),
                        outline=(*GOLD, 255),
                        width=6,
                    )
                    if node_images[idx] is None:
                        # The label is white. On a pale badge it would be
                        # unreadable, so the ink follows the brightness of
                        # the badge it sits on.
                        label_ink, label_edge = _ink_for(node.color)
                        _draw_text_with_shadow(
                            draw,
                            (nx, ny - (int(11 * scale_ratio) if node.sublabel else 0)),
                            node.label,
                            font_node,
                            label_ink,
                            shadow_offset=2,
                            stroke=label_edge,
                            stroke_width=3,
                        )
                        if node.sublabel:
                            _draw_text_with_shadow(
                                draw,
                                (nx, ny + int(26 * scale_ratio)),
                                node.sublabel,
                                font_sub,
                                label_ink,
                                shadow_offset=2,
                                stroke=label_edge,
                                stroke_width=2,
                            )
                else:
                    draw.ellipse(
                        (nx - nr, ny - nr, nx + nr, ny + nr),
                        fill=(26, 34, 56, 235),
                        outline=(78, 96, 138, 180),
                        width=3,
                    )
                    draw.text((nx, ny), "?", font=font_node, fill=TEXT_MUTED, anchor="mm")

            # Comet trail & glowing orb
            if orb_pos is not None and t < reveal_start:
                for k, (tx, ty) in enumerate(trail_pts):
                    ratio = 1.0 - (k / max(1, len(trail_pts)))
                    tr = max(3.0, 14.0 * ratio)
                    draw.ellipse(
                        (tx - tr, ty - tr, tx + tr, ty + tr),
                        fill=(*GOLD_BRIGHT, int(155 * ratio)),
                    )
                _draw_glowing_orb(draw, orb_pos[0], orb_pos[1], r=18.0)

            # Center: circular countdown ring or answer reveal + fact + confetti
            if countdown_start <= t < reveal_start:
                elapsed_cd = t - countdown_start
                rem_ratio = max(0.0, 1.0 - (elapsed_cd / max(0.01, spec.countdown_s)))
                ring_r = 128
                draw.ellipse(
                    (cx - ring_r, cy - ring_r, cx + ring_r, cy + ring_r),
                    fill=(14, 22, 44, 215),
                    outline=(70, 92, 138, 160),
                    width=10,
                )
                draw.arc(
                    (cx - ring_r, cy - ring_r, cx + ring_r, cy + ring_r),
                    start=-90,
                    end=-90 + 360 * rem_ratio,
                    fill=(*GOLD, 255),
                    width=12,
                )
                remaining = max(1, int(math.ceil(reveal_start - t)))
                _draw_text_with_shadow(draw, (cx, cy), str(remaining), font_countdown, GOLD)
            elif t >= reveal_start:
                rev_dt = t - reveal_start
                rev_prog = min(1.0, rev_dt / 0.38)
                scale = 0.72 + 0.28 * _ease_out_back(rev_prog)

                if rev_dt <= 2.5:
                    fade = max(0.0, 1.0 - rev_dt / 2.5)
                    for piece in confetti:
                        px = cx + math.cos(piece.angle) * piece.speed * rev_dt + piece.drift * rev_dt
                        py = cy + math.sin(piece.angle) * piece.speed * rev_dt + 185 * rev_dt * rev_dt
                        s = piece.size * (0.6 + 0.4 * fade)
                        draw.rectangle(
                            (px - s, py - s * 0.6, px + s, py + s * 0.6),
                            fill=(*piece.color, int(235 * fade)),
                        )

                # The answer takes the stage. The ring behind it is
                # dimmed, so that a badge that the card crosses does not
                # look as if it had been cut in half.
                dim_top = max(0, int(cy - radius - node_radius - 40))
                dim_bottom = min(h, int(cy + radius + node_radius + 40))
                draw.rectangle(
                    (0, dim_top, w, dim_bottom),
                    fill=(7, 12, 26, 150),
                )

                box_w = 450 * scale
                box_h = (176 if spec.fact else 142) * scale
                draw.rounded_rectangle(
                    (cx - box_w - 14, cy - box_h - 14, cx + box_w + 14, cy + box_h + 14),
                    radius=44,
                    fill=(*GOLD_GLOW, 55),
                )
                draw.rounded_rectangle(
                    (cx - box_w, cy - box_h, cx + box_w, cy + box_h),
                    radius=38,
                    fill=(14, 24, 48, 245),
                    outline=(*GOLD, 255),
                    width=6,
                )
                y_ans = cy - (44 if spec.fact else 22)
                _draw_text_with_shadow(draw, (cx, y_ans), spec.answer, font_answer, GOLD)
                if spec.answer_subtitle:
                    _draw_text_with_shadow(
                        draw,
                        (cx, y_ans + 66),
                        spec.answer_subtitle,
                        font_answer_sub,
                        TEXT_WHITE,
                        shadow_offset=2,
                    )
                if spec.fact:
                    _draw_text_with_shadow(
                        draw,
                        (cx, y_ans + 124),
                        spec.fact,
                        font_fact,
                        (125, 211, 252),
                        shadow_offset=2,
                    )

            # Bottom progress bar & CTA
            progress = min(1.0, t / max(0.01, spec.total_duration_s))
            bar_y = h - 220
            draw.rounded_rectangle(
                (110, bar_y, w - 110, bar_y + 14),
                radius=7,
                fill=(42, 54, 86, 220),
            )
            if progress > 0:
                draw.rounded_rectangle(
                    (110, bar_y, 110 + (w - 220) * progress, bar_y + 14),
                    radius=7,
                    fill=(*GOLD, 255),
                )
            # The bottom line: the position of the question while it is
            # open, the call to action once the answer has been given.
            if question_label and t_abs < reveal_start:
                bottom_text = question_label
            elif is_last:
                bottom_text = spec.cta
            else:
                bottom_text = question_label or spec.cta
            _draw_text_with_shadow(draw, (w / 2, h - 145), bottom_text, font_cta, TEXT_WHITE, shadow_offset=2)

            composed = Image.alpha_composite(frame, overlay).convert("RGB")
            proc.stdin.write(composed.tobytes())

        proc.stdin.close()
        stderr_bytes = proc.stderr.read() if proc.stderr else b""
        ret = proc.wait()
        if ret != 0:
            raise RuntimeError(
                f"FFmpeg failed with exit code {ret}:\n{stderr_bytes.decode('utf-8', 'replace')[-2000:]}"
            )

    logger.info("Orbit quiz rendered: %s (%d bytes)", output_path, output_path.stat().st_size)
    return output_path


def render_orbit_quiz_pack(
    specs: Sequence[OrbitQuizSpec],
    output_path: Path,
    ffmpeg_binary: str | None = None,
    narrate: bool = True,
) -> Path:
    """Render 1 or more Orbit Quiz questions into a single seamless MP4 Reel.

    When ``narrate`` is on, the finished video is given a Turkish voice.
    A voice that cannot be produced leaves the video as it is: the upload
    matters more than the narration.
    """
    if not specs:
        raise ValueError("specs must not be empty.")
    # Every answer stays on the screen long enough to be read out loud
    # and, in the last question, long enough to say the call to action
    # as well.
    specs = list(specs)
    specs = [
        replace(spec, reveal_s=spec.reveal_s + REVEAL_SLACK_S) for spec in specs
    ]
    # The last answer also has to carry the call to action.
    specs[-1] = replace(specs[-1], reveal_s=specs[-1].reveal_s + CTA_SLOT_S)

    # The cards have to stay on the screen for as long as the words
    # that belong to them are spoken. Otherwise the voice is still
    # reading when the card has gone, and the next question starts on
    # top of it.
    specs = fit_specs_to_voice(specs)

    ffmpeg_bin = ffmpeg_binary or resolve_ffmpeg_binary()

    def _render(current: Sequence[OrbitQuizSpec]) -> Path:
        if len(current) == 1:
            return render_orbit_quiz(
                current[0],
                output_path,
                ffmpeg_binary=ffmpeg_bin,
                question_label=_question_label(current, 0),
                is_last=True,
            )

        output_path.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            clips: list[Path] = []
            for idx, spec in enumerate(current):
                clip = tmp_dir / f"part_{idx:02d}.mp4"
                logger.info("Rendering quiz %d/%d: %s", idx + 1, len(current), spec.answer)
                render_orbit_quiz(
                    spec,
                    clip,
                    ffmpeg_binary=ffmpeg_bin,
                    question_label=_question_label(current, idx),
                    is_last=idx == len(current) - 1,
                )
                clips.append(clip)

            concat_file = tmp_dir / "concat.txt"
            lines = [f"file '{c.as_posix()}'" for c in clips]
            concat_file.write_text("\n".join(lines) + "\n", encoding="utf-8")

            cmd = [
                ffmpeg_bin,
                "-y",
                "-hide_banner",
                "-f",
                "concat",
                "-safe",
                "0",
                "-i",
                str(concat_file),
                "-c",
                "copy",
                "-movflags",
                "+faststart",
                str(output_path),
            ]
            completed = subprocess.run(cmd, capture_output=True, text=True)
            if completed.returncode != 0:
                raise RuntimeError(
                    f"FFmpeg concat failed (exit {completed.returncode}):\n{completed.stderr[-2000:]}"
                )

        logger.info(
            "Orbit quiz pack (%d questions) rendered: %s (%d bytes)",
            len(current),
            output_path,
            output_path.stat().st_size,
        )
        return output_path

    rendered = _render(specs)
    if not narrate:
        return rendered

    rendered = _narrate(rendered, specs, ffmpeg_bin, narrate)

    # The voice is the one thing that cannot be predicted exactly. When
    # the words turned out to be longer than the room that was left for
    # them, the video is made again, this time with the cards measured
    # against the voice that was actually recorded.
    try:
        fits, reason = voice_fits(rendered)
        if not fits:
            logger.warning("The voice does not fit the video: %s", reason)
            measured = measured_durations(rendered)
            if measured:
                longer = fit_specs_to_voice(specs, measured=measured)
                new_total = sum(s.total_duration_s for s in longer) + longer[0].hook_s
                if longer != specs and new_total <= MAX_VIDEO_S:
                    logger.info("The video is made again with the measured voice.")
                    specs = longer
                    rendered = _render(specs)
                    rendered = _narrate(rendered, specs, ffmpeg_bin, narrate)
                elif new_total > MAX_VIDEO_S:
                    logger.warning(
                        "The voice needs %.1fs, which is longer than a short may be.",
                        new_total,
                    )
    except Exception as exc:  # noqa: BLE001 - a missing voice is not a failed upload
        logger.warning("The voice could not be checked: %s", exc)

    return rendered


def _narrate(
    video_path: Path,
    specs: Sequence[OrbitQuizSpec],
    ffmpeg_binary: str,
    narrate: bool,
) -> Path:
    """Give the video a spoken voice, when the service is reachable.

    The import is local on purpose: the voice module needs the settings,
    and the settings need the rest of the engine. A failure here must never
    cost an upload, so the video is returned as it is.
    """
    if not narrate:
        return video_path
    try:
        from shorts_engine.config import load_settings
        from shorts_engine.services.quiz_voiceover import narrate_pack

        return narrate_pack(
            specs,
            video_path,
            load_settings(),
            ffmpeg_binary,
            enabled=True,
        )
    except Exception as exc:  # noqa: BLE001 - a missing voice is not a failed upload
        logger.warning("The video could not be narrated: %s", exc)
        return video_path


def _clean_hook(raw: str) -> str:
    """Normalise a CTA string into a punchy title fragment.

    A trailing question mark is kept (the hook IS a question), but trailing
    exclamation marks and stray punctuation are removed.
    """
    text = " ".join((raw or "").split()).strip()
    text = text.rstrip("!. ").strip()
    if text and text[0].islower():
        text = text[0].upper() + text[1:]
    return text


# Topic tag sets per series family. A pack about movies must not be tagged
# "football" — mismatched tags hurt search matching and recommendation.
_TR_TOPIC_TAGS: dict[str, list[str]] = {
    "FUTBOL": ["futbol", "tahminoyunu", "futbolvideo"],
    "SPOR": ["spor", "tahminoyunu", "sporvideo"],
    "FİLM": ["film", "dizi", "tahminoyunu"],
    "COĞRAFYA": ["cografya", "ulkeler", "tahminoyunu"],
    "TEKNOLOJİ": ["teknoloji", "markalar", "tahminoyunu"],
}

_EN_TOPIC_TAGS: dict[str, list[str]] = {
    "FOOTY": ["football", "soccer", "guesstheplayer"],
    "SPORTS": ["sports", "trivia", "guesstheplayer"],
    "MOVIES": ["movies", "trivia", "movietrivia"],
    "GEO": ["geography", "countries", "trivia"],
    "TECH": ["technology", "brands", "trivia"],
}


def _series_family(series: str) -> str:
    """``"FİLM #15 • 1/3"`` -> ``"FİLM"``."""
    prefix = (series or "").split("•")[0].strip()
    return prefix.split("#")[0].strip().upper()


def _default_upload_metadata(
    specs: Sequence[OrbitQuizSpec],
    language: str = "tr",
) -> tuple[str, str, list[str]]:
    """Build title / description / tags for an Orbit Quiz Short.

    The series counter (``(FUTBOL #12)``) is deliberately kept OUT of the
    title: it reads like an archive entry and gives a cold viewer no reason to
    click. The title leads with the hook instead.
    """
    first = specs[0]
    count = len(specs)
    hook = _clean_hook(first.hook or first.cta)
    question = _clean_hook(first.question)
    family = _series_family(first.series)

    if language == "en":
        if count > 1:
            # Avoid "3/3" twice when the hook already promises a score.
            if "3/3" in hook or "out of 3" in hook.lower():
                title = f"{hook} #shorts"
            else:
                title = f"{hook} - Can You Get 3/3? #shorts"
        else:
            title = f"{question} #shorts"
        title = title[:100].strip()
        description = (
            f"{hook}\n\n"
            + (
                f"Guess all {count} of them from the clues! "
                "Comment your score and which clue gave it away!"
                if count > 1
                else f"{first.question}\nComment your guess below!"
            )
            + "\n\n"
            "\U0001f447 Drop your score in the comments\n\n"
            "#shorts #quiz #trivia #shortsquiz"
        )
        topic_tags = _EN_TOPIC_TAGS.get(family, ["trivia", "quiz", "shortsquiz"])
        tags = ["shorts", "quiz", *topic_tags]
        return title, description, tags

    if count > 1:
        # Avoid "3/3" twice when the hook already promises a score.
        if "3/3" in hook or "kaç/3" in hook.lower():
            title = f"{hook} #shorts"
        else:
            title = f"{hook} - 3/3 Yapabilir misin? #shorts"
    else:
        title = f"{question} #shorts"
    title = title[:100].strip()
    description = (
        f"{hook}\n\n"
        + (
            f"Bu videoda {count} farklı soru var! Her ipucunda cevap biraz daha açılıyor.\n"
            "Kaç/3 bildin? Cevabını ve kaçıncı adımda bildiğini yorumlara yaz!\n\n"
            "\U0001f447 Tahminini yorumlara yaz, sonucu birlikte görelim"
            if count > 1
            else f"{first.question}\nCevabını yorumlara yaz!\n\n\U0001f447 Tahminini yorumlara yaz"
        )
        + "\n\n"
        "#shorts #quiz #tahmin #tahminet #bilgiyarışması #shortsvideo"
    )
    topic_tags = _TR_TOPIC_TAGS.get(family, ["tahmin", "tahminet", "bilgiyarışması"])
    tags = ["shorts", "quiz", *topic_tags, "shortsvideo"]
    return title, description, tags


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Render an animated Orbit Quiz (Tahmin Çemberi) Short (single or multi-question pack)."
    )
    parser.add_argument("spec_json", type=Path, help="Path to the quiz JSON specification.")
    parser.add_argument(
        "-o",
        "--output",
        type=Path,
        default=None,
        help="Output MP4 path (default: shorts_engine/output/orbit_<stem>.mp4).",
    )
    parser.add_argument(
        "--upload",
        action="store_true",
        help="Upload the rendered video to YouTube using shorts_engine/token.json.",
    )
    parser.add_argument(
        "--privacy",
        type=str,
        default=None,
        choices=["public", "private", "unlisted"],
        help="Override YOUTUBE_PRIVACY_STATUS when using --upload.",
    )
    parser.add_argument(
        "--title",
        type=str,
        default=None,
        help="Custom YouTube video title when using --upload.",
    )
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s | %(levelname)-7s | %(message)s")

    specs = load_quiz_specs(args.spec_json)
    out = args.output or (Path("shorts_engine/output") / f"orbit_{args.spec_json.stem}.mp4")
    render_orbit_quiz_pack(specs, out)

    if args.upload:
        from dataclasses import replace

        from shorts_engine.config import load_settings
        from shorts_engine.services.youtube_client import upload_video

        cfg = load_settings()
        cfg = replace(cfg, youtube_contains_synthetic_media=False)
        if args.privacy:
            cfg = replace(cfg, youtube_privacy_status=args.privacy)
        title, description, tags = _default_upload_metadata(specs)
        if args.title:
            title = args.title.strip()[:100]
        video_id = upload_video(
            video_path=out,
            title=title,
            description=description,
            tags=tags,
            settings=cfg,
        )
        logger.info("Uploaded Orbit Quiz to YouTube: https://www.youtube.com/shorts/%s", video_id)
    return 0


if __name__ == "__main__":
    sys.exit(main())
