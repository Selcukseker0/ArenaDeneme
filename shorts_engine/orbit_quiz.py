"""Programmatic 'Orbit Quiz' (Tahmin Çemberi) Shorts generator.

Renders smooth 9:16 (1080x1920) motion-graphics videos directly with Pillow
and raw FFmpeg (no MoviePy, no external paid APIs) plus procedurally
synthesized royalty-free sound effects (pop, tick, reveal chime).

Supports any sequential quiz format:
- Footballer transfer history
- Actor / director filmography
- TV series journey
- Music artist hit songs
- Brands, historical figures, recipes, games, etc.
"""

from __future__ import annotations

import argparse
import json
import logging
import math
import struct
import subprocess
import sys
import tempfile
import wave
from dataclasses import dataclass, field
from pathlib import Path
from typing import Sequence

from PIL import Image, ImageDraw, ImageFont

from shorts_engine.config import resolve_ffmpeg_binary

logger = logging.getLogger(__name__)

# Palette defaults (dark cinematic broadcast look)
BG_TOP = (10, 14, 28)
BG_BOTTOM = (22, 16, 42)
RING_COLOR = (68, 86, 130)
PATH_COLOR = (255, 214, 70)
ORB_COLOR = (255, 238, 120)
ORB_GLOW = (255, 165, 30)
TEXT_WHITE = (248, 250, 255)
TEXT_MUTED = (170, 182, 210)
ACCENT_DEFAULT = (96, 165, 250)


@dataclass(frozen=True)
class OrbitNode:
    """Single stop/clue placed around the circle."""

    label: str
    sublabel: str = ""
    color: tuple[int, int, int] = ACCENT_DEFAULT


@dataclass(frozen=True)
class OrbitQuizSpec:
    """Complete specification for one Orbit Quiz video."""

    title: str
    question: str
    answer: str
    answer_subtitle: str = ""
    difficulty: str = "7/10"
    cta: str = "Kaçıncı adımda bildin? Yoruma yaz!"
    nodes: list[OrbitNode] = field(default_factory=list)
    width: int = 1080
    height: int = 1920
    fps: int = 30
    intro_s: float = 0.9
    step_s: float = 1.45
    hold_s: float = 0.35
    countdown_s: float = 3.0
    reveal_s: float = 3.2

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


def _parse_hex_color(raw: str | Sequence[int] | None) -> tuple[int, int, int]:
    if raw is None:
        return ACCENT_DEFAULT
    if isinstance(raw, (list, tuple)) and len(raw) == 3:
        return (int(raw[0]), int(raw[1]), int(raw[2]))
    s = str(raw).strip().lstrip("#")
    if len(s) == 6:
        return (int(s[0:2], 16), int(s[2:4], 16), int(s[4:6], 16))
    return ACCENT_DEFAULT


def load_quiz_spec(path: Path) -> OrbitQuizSpec:
    """Load an ``OrbitQuizSpec`` from a JSON file."""
    data = json.loads(path.read_text(encoding="utf-8"))
    nodes = [
        OrbitNode(
            label=str(n["label"]),
            sublabel=str(n.get("sublabel", "")),
            color=_parse_hex_color(n.get("color")),
        )
        for n in data["nodes"]
    ]
    if len(nodes) < 2:
        raise ValueError("An orbit quiz needs at least 2 nodes.")
    return OrbitQuizSpec(
        title=str(data.get("title", "TAHMİN ET")),
        question=str(data.get("question", "Bu kim?")),
        answer=str(data["answer"]),
        answer_subtitle=str(data.get("answer_subtitle", "")),
        difficulty=str(data.get("difficulty", "7/10")),
        cta=str(data.get("cta", "Kaçıncı adımda bildin? Yoruma yaz!")),
        nodes=nodes,
        fps=int(data.get("fps", 30)),
        countdown_s=float(data.get("countdown_s", 3.0)),
    )


def _load_font(size: int, bold: bool = True) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    candidates: list[str] = []
    if bold:
        candidates.extend(
            [
                "C:/Windows/Fonts/arialbd.ttf",
                "C:/Windows/Fonts/segoeuib.ttf",
                "C:/Windows/Fonts/calibrib.ttf",
                "C:/Windows/Fonts/impact.ttf",
                "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
                "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
            ]
        )
    else:
        candidates.extend(
            [
                "C:/Windows/Fonts/arial.ttf",
                "C:/Windows/Fonts/segoeui.ttf",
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


def _make_background(width: int, height: int) -> Image.Image:
    """Pre-render a smooth vertical gradient background."""
    bg = Image.new("RGB", (width, height), BG_TOP)
    draw = ImageDraw.Draw(bg)
    for y in range(height):
        ratio = y / max(1, height - 1)
        r = int(BG_TOP[0] + (BG_BOTTOM[0] - BG_TOP[0]) * ratio)
        g = int(BG_TOP[1] + (BG_BOTTOM[1] - BG_TOP[1]) * ratio)
        b = int(BG_TOP[2] + (BG_BOTTOM[2] - BG_TOP[2]) * ratio)
        draw.line([(0, y), (width, y)], fill=(r, g, b))
    return bg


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
    x = u * u * p0[0] + 2 * u * t * p1[0] + t * t * p2[0]
    y = u * u * p0[1] + 2 * u * t * p1[1] + t * t * p2[1]
    return (x, y)


def _control_point(
    p0: tuple[float, float],
    p2: tuple[float, float],
    cx: float,
    cy: float,
    pull: float = 0.32,
) -> tuple[float, float]:
    mx = (p0[0] + p2[0]) / 2.0
    my = (p0[1] + p2[1]) / 2.0
    return (mx + (cx - mx) * pull, my + (cy - my) * pull)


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
    total_samples = max(1, int(spec.total_duration_s * sample_rate))
    samples = [0.0] * total_samples

    # Node arrival pops
    t = spec.intro_s
    _mix_tone(samples, sample_rate, max(0.05, t - 0.1), 0.12, 320, 620, 0.22)
    for _ in range(len(spec.nodes) - 1):
        t += spec.step_s
        _mix_tone(samples, sample_rate, t, 0.11, 260, 580, 0.24)
        t += spec.hold_s

    # Countdown ticks
    countdown_start = t + spec.hold_s
    for sec in range(int(math.ceil(spec.countdown_s))):
        _mix_tone(samples, sample_rate, countdown_start + sec, 0.08, 880, 740, 0.18)

    # Reveal chime chord
    reveal_start = countdown_start + spec.countdown_s
    for freq in (523.25, 659.25, 783.99, 1046.5):
        _mix_tone(samples, sample_rate, reveal_start, 0.65, freq, freq, 0.14)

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


def render_orbit_quiz(
    spec: OrbitQuizSpec,
    output_path: Path,
    ffmpeg_binary: str | None = None,
) -> Path:
    """Render an Orbit Quiz MP4 video using Pillow frames piped into FFmpeg."""
    ffmpeg_bin = ffmpeg_binary or resolve_ffmpeg_binary()
    output_path.parent.mkdir(parents=True, exist_ok=True)

    w, h, fps = spec.width, spec.height, spec.fps
    cx, cy = w / 2.0, h * 0.50
    radius = min(w, h) * 0.34
    node_radius = 86

    bg_base = _make_background(w, h)
    positions = _node_positions(len(spec.nodes), cx, cy, radius)

    font_title = _load_font(54, bold=True)
    font_question = _load_font(42, bold=False)
    font_badge = _load_font(30, bold=True)
    font_node = _load_font(30, bold=True)
    font_sub = _load_font(24, bold=False)
    font_countdown = _load_font(170, bold=True)
    font_answer = _load_font(68, bold=True)
    font_answer_sub = _load_font(36, bold=False)
    font_cta = _load_font(36, bold=True)

    hops = max(0, len(spec.nodes) - 1)
    hop_starts: list[float] = []
    cursor = spec.intro_s
    for _ in range(hops):
        hop_starts.append(cursor)
        cursor += spec.step_s + spec.hold_s
    countdown_start = cursor + spec.hold_s
    reveal_start = countdown_start + spec.countdown_s
    total_frames = max(1, int(round(spec.total_duration_s * fps)))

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
            "20",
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
            t = frame_idx / fps
            frame = bg_base.copy()
            draw = ImageDraw.Draw(frame)

            # Outer decorative orbit ring
            draw.ellipse(
                (cx - radius, cy - radius, cx + radius, cy + radius),
                outline=RING_COLOR,
                width=4,
            )

            # Header badge & title
            badge_text = f"ZORLUK: {spec.difficulty}"
            draw.rounded_rectangle(
                (w / 2 - 170, 95, w / 2 + 170, 152),
                radius=28,
                fill=(40, 52, 90),
                outline=PATH_COLOR,
                width=2,
            )
            draw.text((w / 2, 123), badge_text, font=font_badge, fill=PATH_COLOR, anchor="mm")
            draw.text((w / 2, 215), spec.title, font=font_title, fill=TEXT_WHITE, anchor="mm")
            draw.text((w / 2, 285), spec.question, font=font_question, fill=TEXT_MUTED, anchor="mm")

            # Determine active hop, visited nodes, and orb position
            visited_up_to = 0
            orb_pos: tuple[float, float] | None = positions[0]
            if t >= spec.intro_s and hops > 0:
                for i, start_t in enumerate(hop_starts):
                    end_t = start_t + spec.step_s
                    ctrl = _control_point(positions[i], positions[i + 1], cx, cy)
                    if t >= end_t:
                        visited_up_to = i + 1
                        pts = [
                            _quad_bezier(positions[i], ctrl, positions[i + 1], k / 24)
                            for k in range(25)
                        ]
                        draw.line(pts, fill=PATH_COLOR, width=8)
                        orb_pos = positions[i + 1]
                    elif t >= start_t:
                        prog = _ease_in_out_cubic((t - start_t) / spec.step_s)
                        steps = max(2, int(prog * 24))
                        pts = [
                            _quad_bezier(positions[i], ctrl, positions[i + 1], k / 24)
                            for k in range(steps + 1)
                        ]
                        draw.line(pts, fill=PATH_COLOR, width=8)
                        orb_pos = _quad_bezier(positions[i], ctrl, positions[i + 1], prog)
                        break

            # Draw nodes around the circle
            for idx, (node, (nx, ny)) in enumerate(zip(spec.nodes, positions)):
                is_active = idx <= visited_up_to
                scale = 1.12 if (idx == visited_up_to and t < reveal_start) else 1.0
                nr = node_radius * scale
                fill_col = node.color if is_active else (30, 38, 60)
                outline_col = PATH_COLOR if is_active else (76, 90, 125)
                draw.ellipse(
                    (nx - nr, ny - nr, nx + nr, ny + nr),
                    fill=fill_col,
                    outline=outline_col,
                    width=6 if is_active else 3,
                )
                label_text = node.label if is_active else "?"
                draw.text((nx, ny - (10 if node.sublabel and is_active else 0)), label_text, font=font_node, fill=TEXT_WHITE, anchor="mm")
                if node.sublabel and is_active:
                    draw.text((nx, ny + 26), node.sublabel, font=font_sub, fill=(235, 240, 255), anchor="mm")

            # Glowing moving orb
            if orb_pos is not None and t < reveal_start:
                ox, oy = orb_pos
                draw.ellipse((ox - 30, oy - 30, ox + 30, oy + 30), fill=ORB_GLOW)
                draw.ellipse((ox - 18, oy - 18, ox + 18, oy + 18), fill=ORB_COLOR)

            # Center area: countdown or answer reveal
            if countdown_start <= t < reveal_start:
                remaining = max(1, int(math.ceil(reveal_start - t)))
                draw.text((cx, cy), str(remaining), font=font_countdown, fill=PATH_COLOR, anchor="mm")
            elif t >= reveal_start:
                rev_prog = min(1.0, (t - reveal_start) / 0.35)
                box_w = 430 * (0.85 + 0.15 * _ease_in_out_cubic(rev_prog))
                box_h = 135 * (0.85 + 0.15 * _ease_in_out_cubic(rev_prog))
                draw.rounded_rectangle(
                    (cx - box_w, cy - box_h, cx + box_w, cy + box_h),
                    radius=36,
                    fill=(18, 28, 52),
                    outline=PATH_COLOR,
                    width=6,
                )
                draw.text((cx, cy - 22), spec.answer, font=font_answer, fill=PATH_COLOR, anchor="mm")
                if spec.answer_subtitle:
                    draw.text((cx, cy + 48), spec.answer_subtitle, font=font_answer_sub, fill=TEXT_WHITE, anchor="mm")

            # Bottom progress bar & CTA
            progress = min(1.0, t / max(0.01, spec.total_duration_s))
            bar_y = h - 220
            draw.rounded_rectangle((110, bar_y, w - 110, bar_y + 14), radius=7, fill=(45, 55, 85))
            if progress > 0:
                draw.rounded_rectangle(
                    (110, bar_y, 110 + (w - 220) * progress, bar_y + 14),
                    radius=7,
                    fill=PATH_COLOR,
                )
            draw.text((w / 2, h - 145), spec.cta, font=font_cta, fill=TEXT_WHITE, anchor="mm")

            proc.stdin.write(frame.tobytes())

        proc.stdin.close()
        stderr_bytes = proc.stderr.read() if proc.stderr else b""
        ret = proc.wait()
        if ret != 0:
            raise RuntimeError(
                f"FFmpeg failed with exit code {ret}:\n{stderr_bytes.decode('utf-8', 'replace')[-2000:]}"
            )

    logger.info("Orbit quiz rendered: %s (%d bytes)", output_path, output_path.stat().st_size)
    return output_path


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Render an animated Orbit Quiz (Tahmin Çemberi) Short.")
    parser.add_argument("spec_json", type=Path, help="Path to the quiz JSON specification.")
    parser.add_argument(
        "-o",
        "--output",
        type=Path,
        default=None,
        help="Output MP4 path (default: shorts_engine/output/orbit_<stem>.mp4).",
    )
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s | %(levelname)-7s | %(message)s")

    spec = load_quiz_spec(args.spec_json)
    out = args.output or (Path("shorts_engine/output") / f"orbit_{args.spec_json.stem}.mp4")
    render_orbit_quiz(spec, out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
