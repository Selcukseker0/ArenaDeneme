"""Programmatic 9:16 Chat / Messaging Mini-Story Short generator ($0, zero AI images).

Renders an authentic dark-mode phone chat screen with typing indicators,
pop-in message bubbles, auto-scrolling, synthesized notification SFX, and
a crisp twist/ending card using Pillow + raw FFmpeg pipe.

Completely isolated from `orbit_quiz.py` and `auto_upload.py`.

Usage:
    python -m shorts_engine.chat_story shorts_engine/examples/chat_story_sample.json
"""
from __future__ import annotations

import argparse
import json
import logging
import math
import struct
import subprocess
import tempfile
import wave
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw, ImageFilter, ImageFont

from shorts_engine.config import resolve_ffmpeg_binary

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class ChatMessage:
    sender: str  # "them" | "me" | "system"
    text: str
    time: str = "23:41"
    typing_s: float = 0.9
    hold_s: float = 1.6


@dataclass(frozen=True)
class ChatStorySpec:
    contact_name: str
    contact_status: str
    hook: str
    ending: str
    messages: tuple[ChatMessage, ...]
    width: int = 1080
    height: int = 1920
    fps: int = 30
    intro_s: float = 0.9
    outro_s: float = 2.0
    hook_s: float = 1.6
    title: str = ""
    teaser: str = ""


def load_chat_story(path: Path) -> ChatStorySpec:
    data: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
    msgs = tuple(
        ChatMessage(
            sender=str(m.get("sender", "them")),
            text=str(m["text"]),
            time=str(m.get("time", "23:41")),
            typing_s=float(m.get("typing_s", 0.9)),
            hold_s=float(m.get("hold_s", 1.6)),
        )
        for m in data["messages"]
    )
    return ChatStorySpec(
        contact_name=str(data["contact_name"]),
        contact_status=str(data.get("contact_status", "çevrimiçi")),
        hook=str(data.get("hook", "")),
        ending=str(data.get("ending", "")),
        messages=msgs,
        fps=int(data.get("fps", 30)),
        intro_s=float(data.get("intro_s", 0.9)),
        outro_s=float(data.get("outro_s", 2.0)),
        hook_s=float(data.get("hook_s", 1.6)),
        title=str(data.get("title", "")),
        teaser=str(data.get("teaser", "")),
    )


def _load_font(size: int, bold: bool = False) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    candidates = [
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf" if bold else "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "C:/Windows/Fonts/arialbd.ttf" if bold else "C:/Windows/Fonts/arial.ttf",
        "C:/Windows/Fonts/segoeuib.ttf" if bold else "C:/Windows/Fonts/segoeui.ttf",
    ]
    for p in candidates:
        if Path(p).is_file():
            return ImageFont.truetype(p, size)
    return ImageFont.load_default()


def _wrap_text(draw: ImageDraw.ImageDraw, text: str, font: ImageFont.ImageFont, max_w: int) -> list[str]:
    words = text.split()
    lines: list[str] = []
    cur = ""
    for w in words:
        test = f"{cur} {w}".strip()
        if draw.textlength(test, font=font) <= max_w:
            cur = test
        else:
            if cur:
                lines.append(cur)
            cur = w
    if cur:
        lines.append(cur)
    return lines or [""]


def _synth_sfx(events: list[tuple[float, str]], total_s: float, wav_path: Path, sr: int = 44100) -> None:
    n_samples = max(1, int(total_s * sr))
    buf = [0.0] * n_samples
    for t0, kind in events:
        start = int(t0 * sr)
        dur = 0.09 if kind == "them" else 0.06
        freq = 880.0 if kind == "them" else 520.0
        length = int(dur * sr)
        for i in range(length):
            idx = start + i
            if 0 <= idx < n_samples:
                env = math.exp(-i / (sr * 0.025))
                tone = math.sin(2.0 * math.pi * (freq + (180.0 * i / max(1, length))) * i / sr)
                buf[idx] += 0.25 * env * tone
    with wave.open(str(wav_path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        frames = bytearray()
        for s in buf:
            val = max(-1.0, min(1.0, s))
            frames += struct.pack("<h", int(val * 32767))
        wf.writeframes(bytes(frames))


def _render_hook_card(spec: ChatStorySpec, w: int, h: int, t: float) -> Image.Image:
    """Full-screen hook card shown before the chat UI appears.

    The chat screen itself is a weak first frame (small text on a dark
    background). The hook card leads with one huge, readable line so the
    Shorts feed stops on a legible frame.
    """
    dur = max(0.01, spec.hook_s)
    appear = min(1.0, t / 0.32)
    ease = 1 - (1 - appear) ** 3
    fade = 1.0 if t < dur - 0.3 else max(0.0, (dur - t) / 0.3)

    # Work on RGB so stripes/glow can be blended instead of pasted.
    img = Image.new("RGB", (w, h), (8, 14, 20))
    glow = Image.new("L", (w, h), 0)
    gd = ImageDraw.Draw(glow)
    gd.ellipse(
        (w / 2 - w * 0.8, h * 0.10, w / 2 + w * 0.8, h * 0.10 + w * 1.5),
        fill=int(72 * fade),
    )
    glow = glow.filter(ImageFilter.GaussianBlur(radius=130))
    img = Image.composite(Image.new("RGB", (w, h), (12, 92, 74)), img, glow)

    # Diagonal stripes for motion energy (blended, not pasted).
    stripe_layer = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    sd = ImageDraw.Draw(stripe_layer)
    for i in range(-2, 14):
        x = int(i * 120 + (1 - ease) * 180)
        sd.polygon(
            [(x, h), (x + 42, h), (x + 42 + 320, 0), (x + 320, 0)],
            fill=(255, 255, 255, 14),
        )
    img = Image.alpha_composite(img.convert("RGBA"), stripe_layer).convert("RGB")
    draw = ImageDraw.Draw(img, "RGBA")

    # Contact chip.
    chip_font = _load_font(36, bold=True)
    chip_txt = spec.contact_name or "BILINMEYEN"
    cw = int(draw.textlength(chip_txt, font=chip_font))
    cy = int(h * 0.21)
    draw.rounded_rectangle(
        (w / 2 - cw / 2 - 44, cy - 50, w / 2 + cw // 2 + 44, cy + 50),
        radius=50,
        fill=(31, 44, 52, int(245 * fade * ease)),
        outline=(16, 185, 129, int(235 * fade * ease)),
        width=4,
    )
    draw.ellipse(
        (w / 2 - cw / 2 - 32, cy - 32, w / 2 - cw / 2 + 32, cy + 32),
        fill=(16, 185, 129, int(255 * fade * ease)),
    )
    draw.text(
        (w / 2 + 12, cy),
        chip_txt,
        font=chip_font,
        fill=(241, 245, 249, int(255 * fade * ease)),
        anchor="mm",
    )

    # The headline: the biggest element in the video.
    font = _load_font(96, bold=True)
    lines = _wrap_text(draw, spec.hook.upper(), font, w - 140)
    while len(lines) > 3:
        font = _load_font(int(font.size * 0.86), bold=True)
        lines = _wrap_text(draw, spec.hook.upper(), font, w - 140)
    line_h = int(font.size * 1.14)
    block_h = line_h * len(lines)
    y = int(h * 0.48) - block_h // 2 + line_h // 2
    for i, line in enumerate(lines):
        colour = (250, 204, 21) if i % 2 == 0 else (255, 255, 255)
        alpha = int(255 * fade * ease)
        draw.text((w / 2 + 4, y + 5), line, font=font, fill=(0, 0, 0, int(190 * alpha / 255)), anchor="mm")
        draw.text((w / 2, y), line, font=font, fill=(*colour, alpha), anchor="mm")
        y += line_h

    # Bottom teaser line.
    if spec.teaser:
        t_font = _load_font(42, bold=True)
        t_lines = _wrap_text(draw, spec.teaser.upper(), t_font, w - 160)[:2]
        ty = int(h * 0.80)
        alpha = int(255 * fade * ease)
        for line in t_lines:
            draw.text((w / 2 + 3, ty + 3), line, font=t_font, fill=(0, 0, 0, int(170 * alpha / 255)), anchor="mm")
            draw.text((w / 2, ty), line, font=t_font, fill=(226, 232, 240, alpha), anchor="mm")
            ty += 56

    return img.convert("RGB")


def render_chat_story(spec: ChatStorySpec, output_path: Path, ffmpeg_binary: str | None = None) -> Path:
    ffmpeg_bin = ffmpeg_binary or resolve_ffmpeg_binary()
    output_path.parent.mkdir(parents=True, exist_ok=True)
    w, h, fps = spec.width, spec.height, spec.fps

    font_hook = _load_font(42, bold=True)
    font_name = _load_font(40, bold=True)
    font_status = _load_font(26, bold=False)
    font_msg = _load_font(34, bold=False)
    font_time = _load_font(20, bold=False)
    font_end = _load_font(54, bold=True)

    # Pre-build timeline
    timeline: list[tuple[float, float, int, bool]] = []  # (t_start, t_end, msg_idx_shown, is_typing)
    sfx_events: list[tuple[float, str]] = []
    hook_s = spec.hook_s if spec.hook else 0.0
    t = hook_s + spec.intro_s
    for idx, msg in enumerate(spec.messages):
        if msg.sender == "them" and msg.typing_s > 0:
            timeline.append((t, t + msg.typing_s, idx, True))
            t += msg.typing_s
        sfx_events.append((t, msg.sender))
        timeline.append((t, t + msg.hold_s, idx + 1, False))
        t += msg.hold_s
    total_s = t + spec.outro_s
    total_frames = int(total_s * fps)

    with tempfile.TemporaryDirectory() as tmp:
        wav_path = Path(tmp) / "sfx.wav"
        _synth_sfx(sfx_events, total_s, wav_path)

        cmd = [
            ffmpeg_bin, "-y",
            "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{w}x{h}", "-r", str(fps), "-i", "-",
            "-i", str(wav_path),
            "-c:v", "libx264", "-pix_fmt", "yuv420p", "-preset", "veryfast", "-crf", "20",
            "-c:a", "aac", "-b:a", "128k", "-shortest", "-movflags", "+faststart",
            str(output_path),
        ]
        proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stderr=subprocess.PIPE)
        assert proc.stdin is not None

        chat_top, chat_bottom = 290, 1700
        chat_left, chat_right = 54, w - 54
        bubble_max_w = 700
        dummy_draw = ImageDraw.Draw(Image.new("RGB", (10, 10)))

        # Pre-measure bubbles
        measured = []
        for msg in spec.messages:
            lines = _wrap_text(dummy_draw, msg.text, font_msg, bubble_max_w - 56)
            bw = int(max(dummy_draw.textlength(ln, font=font_msg) for ln in lines)) + 64
            if msg.sender == "me":
                bw = max(bw, 170)
            bh = len(lines) * 44 + 48
            measured.append((lines, bw, bh))

        for fi in range(total_frames):
            cur_t = fi / fps

            # Hook card occupies the first seconds of the video.
            if hook_s > 0 and cur_t < hook_s:
                hook_frame = _render_hook_card(spec, w, h, cur_t)
                proc.stdin.write(hook_frame.tobytes())
                continue

            img = Image.new("RGB", (w, h), (11, 20, 26))
            draw = ImageDraw.Draw(img)

            # Hook banner at top
            if spec.hook:
                draw.rounded_rectangle((40, 34, w - 40, 118), radius=24, fill=(30, 41, 59))
                draw.text((w // 2, 76), spec.hook, font=font_hook, fill=(250, 204, 21), anchor="mm")

            # Contact header bar
            draw.rounded_rectangle((40, 138, w - 40, 264), radius=26, fill=(31, 44, 52))
            draw.ellipse((68, 160, 152, 244), fill=(16, 185, 129))
            draw.text((110, 202), spec.contact_name[:1].upper(), font=font_name, fill=(255, 255, 255), anchor="mm")
            draw.text((178, 186), spec.contact_name, font=font_name, fill=(241, 245, 249), anchor="lm")

            shown_count = 0
            is_typing = False
            for ts, te, cnt, typ in timeline:
                if ts <= cur_t < te:
                    shown_count = cnt
                    is_typing = typ
                    break
            else:
                if cur_t >= hook_s + spec.intro_s:
                    shown_count = len(spec.messages)

            status_txt = "yazıyor..." if is_typing else spec.contact_status
            status_col = (52, 211, 153) if is_typing else (148, 163, 184)
            draw.text((178, 226), status_txt, font=font_status, fill=status_col, anchor="lm")

            # Message input bar (bottom). It anchors the composition and makes
            # the frame read as a real chat app instead of a floating dialog.
            bar_top = h - 150
            draw.rounded_rectangle((54, bar_top, w - 54, bar_top + 96), radius=48, fill=(31, 44, 52))
            draw.text((100, bar_top + 48), "Mesaj yaz...", font=font_status, fill=(120, 135, 150), anchor="lm")
            draw.ellipse((w - 138, bar_top + 20, w - 72, bar_top + 76), fill=(16, 185, 129))
            draw.polygon(
                [
                    (w - 116, bar_top + 36),
                    (w - 96, bar_top + 48),
                    (w - 116, bar_top + 60),
                    (w - 108, bar_top + 48),
                ],
                fill=(11, 20, 26),
            )

            # Compute total height of visible messages for auto-scroll.
            # Messages are bottom-anchored (like a real chat app) and sit right
            # above the input bar; the hook card covers the empty first frame.
            total_mh = sum(measured[i][2] + 22 for i in range(shown_count))
            if is_typing:
                total_mh += 94
            avail_h = chat_bottom - chat_top
            y = chat_top + max(0, avail_h - total_mh) if total_mh < avail_h else chat_bottom - total_mh

            for i in range(shown_count):
                msg = spec.messages[i]
                lines, bw, bh = measured[i]
                if y + bh > chat_top - 20 and y < chat_bottom + 20:
                    if msg.sender == "system":
                        draw.rounded_rectangle((w // 2 - bw // 2, y, w // 2 + bw // 2, y + bh - 10), radius=18, fill=(30, 41, 59))
                        draw.text((w // 2, y + (bh - 10) // 2), lines[0], font=font_status, fill=(226, 232, 240), anchor="mm")
                    elif msg.sender == "me":
                        x2 = chat_right
                        x1 = x2 - bw
                        draw.rounded_rectangle((x1, y, x2, y + bh), radius=26, fill=(0, 92, 75))
                        for li, ln in enumerate(lines):
                            draw.text((x1 + 26, y + 18 + li * 44), ln, font=font_msg, fill=(241, 245, 249))
                        draw.text((x2 - 22, y + bh - 18), f"{msg.time} ✓✓", font=font_time, fill=(134, 239, 172), anchor="rm")
                    else:
                        x1 = chat_left
                        x2 = x1 + bw
                        draw.rounded_rectangle((x1, y, x2, y + bh), radius=26, fill=(32, 44, 51))
                        for li, ln in enumerate(lines):
                            draw.text((x1 + 26, y + 18 + li * 44), ln, font=font_msg, fill=(241, 245, 249))
                        draw.text((x2 - 22, y + bh - 18), msg.time, font=font_time, fill=(148, 163, 184), anchor="rm")
                y += bh + 22

            # Typing bubble
            if is_typing:
                draw.rounded_rectangle((chat_left, y, chat_left + 168, y + 72), radius=26, fill=(32, 44, 51))
                phase = (cur_t * 6.0) % 3.0
                for d in range(3):
                    dy = -6 if int(phase) == d else 0
                    cx_d = chat_left + 44 + d * 40
                    cy_d = y + 36 + dy
                    draw.ellipse((cx_d - 9, cy_d - 9, cx_d + 9, cy_d + 9), fill=(148, 163, 184))

            # Ending twist overlay
            if cur_t >= total_s - spec.outro_s and spec.ending:
                overlay = Image.new("RGBA", (w, h), (0, 0, 0, 205))
                img = Image.alpha_composite(img.convert("RGBA"), overlay).convert("RGB")
                draw = ImageDraw.Draw(img)
                end_lines = _wrap_text(draw, spec.ending, font_end, w - 200)
                # The twist stands on its own card. Without it the words
                # sit on top of the chat and neither can be read.
                box_h = len(end_lines) * 68 + 72
                box_w = min(w - 80, 780)
                box_y = h // 2 - box_h // 2
                draw.rounded_rectangle(
                    (w // 2 - box_w // 2, box_y, w // 2 + box_w // 2, box_y + box_h),
                    radius=36,
                    fill=(14, 24, 48),
                    outline=(250, 204, 21),
                    width=5,
                )
                ey = box_y + 36
                for li, ln in enumerate(end_lines):
                    draw.text((w // 2, ey + li * 68), ln, font=font_end, fill=(250, 204, 21), anchor="mm")

            proc.stdin.write(img.tobytes())

        proc.stdin.close()
        stderr = proc.stderr.read().decode("utf-8", errors="replace") if proc.stderr else ""
        if proc.wait() != 0:
            raise RuntimeError(f"FFmpeg failed:\n{stderr[-1500:]}")
    logger.info("Rendered Chat Story Short -> %s (%.1fs)", output_path, total_s)
    return output_path


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Render a 9:16 Chat / Messaging Mini-Story Short.")
    parser.add_argument("spec_json", type=Path, help="Path to the chat story JSON file.")
    parser.add_argument("-o", "--output", type=Path, default=None)
    parser.add_argument("--upload", action="store_true", help="Upload to YouTube after rendering.")
    parser.add_argument("--privacy", choices=["public", "private", "unlisted"], default="public")
    parser.add_argument("--title", type=str, default=None)
    parser.add_argument("--token-path", type=Path, default=None)
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s | %(levelname)-7s | %(message)s")

    spec = load_chat_story(args.spec_json)
    out = args.output or (Path("shorts_engine/output") / f"chat_{args.spec_json.stem}.mp4")
    render_chat_story(spec, out)

    if args.upload:
        from dataclasses import replace

        from shorts_engine.config import load_settings
        from shorts_engine.services.youtube_client import upload_video

        cfg = load_settings()
        if args.token_path is not None:
            cfg = replace(cfg, token_path=args.token_path)
        cfg = replace(cfg, youtube_privacy_status=args.privacy, youtube_contains_synthetic_media=False)
        title = (args.title or f"{spec.hook} #shorts").strip()[:100]
        description = (
            f"{spec.hook}\n{spec.ending}\n\n"
            "Devamı için abone ol ve yorumlarda tahminini yaz!\n\n"
            "#shorts #hikaye #gerilim #mesaj #minidizi"
        )
        tags = ["shorts", "hikaye", "gerilim", "mesaj", "minidizi", "whatsapp"]
        video_id = upload_video(video_path=out, title=title, description=description, tags=tags, settings=cfg)
        logger.info("Uploaded Chat Story to YouTube: https://www.youtube.com/shorts/%s", video_id)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
