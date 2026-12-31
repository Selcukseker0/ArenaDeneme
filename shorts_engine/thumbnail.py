"""Custom YouTube thumbnail generation for Shorts.

YouTube auto-picks the thumbnail frame, which for the Orbit Quiz / Chat Story
formats lands on a near-empty or mid-transition frame. A hand-built thumbnail
with a big readable hook is the single biggest click-through lever.

Two designs are provided:

* :func:`render_quiz_thumbnail` — bold "3/3 KAÇ?" style poster for Orbit Quiz.
* :func:`render_story_thumbnail` — chat-screenshot poster for Chat Story.

Both output 1280x720 JPEG (YouTube's required 16:9 thumbnail size, max 2 MB).
"""

from __future__ import annotations

import logging
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter

from shorts_engine.graphics import (
    draw_text_shadow,
    fit_text,
    load_font,
    text_width,
    vertical_gradient,
    wrap_text,
)

logger = logging.getLogger(__name__)

THUMB_WIDTH = 1280
THUMB_HEIGHT = 720

GOLD = (255, 214, 70)
GOLD_BRIGHT = (255, 245, 180)
WHITE = (248, 250, 255)
MUTED = (186, 198, 226)
DARK = (8, 12, 26)


def _save_jpeg(image: Image.Image, path: Path) -> Path:
    """Save as JPEG, degrading quality until the file fits YouTube's 2 MB cap."""
    path.parent.mkdir(parents=True, exist_ok=True)
    for quality in (92, 86, 78, 68, 55):
        image.save(path, format="JPEG", quality=quality, optimize=True, progressive=True)
        if path.stat().st_size <= 2 * 1024 * 1024:
            break
    logger.info("Thumbnail written: %s (%d bytes)", path, path.stat().st_size)
    return path


def _base_canvas(top: tuple[int, int, int], bottom: tuple[int, int, int]) -> Image.Image:
    """Dark studio background with a soft top glow and subtle stripes."""
    img = vertical_gradient(THUMB_WIDTH, THUMB_HEIGHT, top, bottom).convert("RGB")

    glow = Image.new("L", (THUMB_WIDTH, THUMB_HEIGHT), 0)
    gd = ImageDraw.Draw(glow)
    gd.ellipse((240, -240, 1040, 620), fill=64)
    glow = glow.filter(ImageFilter.GaussianBlur(radius=120))
    img = Image.composite(Image.new("RGB", (THUMB_WIDTH, THUMB_HEIGHT), (44, 62, 120)), img, glow)

    # Very subtle diagonal texture (blended, never pasted opaque).
    stripes = Image.new("RGBA", (THUMB_WIDTH, THUMB_HEIGHT), (0, 0, 0, 0))
    sd = ImageDraw.Draw(stripes)
    for i in range(-2, 16):
        x = i * 130
        sd.polygon(
            [(x, THUMB_HEIGHT), (x + 30, THUMB_HEIGHT), (x + 30 + 240, 0), (x + 240, 0)],
            fill=(255, 255, 255, 7),
        )
    return Image.alpha_composite(img.convert("RGBA"), stripes).convert("RGB")


def _pill(
    draw: ImageDraw.ImageDraw,
    center: tuple[int, int],
    text: str,
    font,
    fill: tuple[int, int, int, int],
    text_fill: tuple[int, int, int] = WHITE,
    outline: tuple[int, int, int, int] | None = None,
    pad_x: int = 26,
    pad_y: int = 12,
) -> None:
    """Draw a rounded pill centred on ``center``."""
    tw = int(text_width(draw, text, font))
    th = int(font.size * 1.15)
    box = (
        center[0] - tw // 2 - pad_x,
        center[1] - th // 2 - pad_y,
        center[0] + tw // 2 + pad_x,
        center[1] + th // 2 + pad_y,
    )
    draw.rounded_rectangle(box, radius=(box[3] - box[1]) // 2, fill=fill, outline=outline, width=3)
    draw.text((center[0], center[1]), text, font=font, fill=text_fill, anchor="mm")


def render_quiz_thumbnail(
    output_path: Path,
    hook: str,
    series: str = "",
    answer_hint: str = "",
    accent: tuple[int, int, int] = (96, 165, 250),
    language: str = "tr",
) -> Path:
    """Build a bold poster thumbnail for an Orbit Quiz Short.

    ``answer_hint`` should be a *clue*, not the answer: revealing the answer on
    the thumbnail burns the video's payoff and hurts watch-through.

    ``language`` switches the few fixed labels so the EN channel never shows
    Turkish chrome on an English video.
    """
    img = _base_canvas((16, 24, 52), (7, 10, 22))
    draw = ImageDraw.Draw(img, "RGBA")

    # Top-left brand pill.
    brand_font = load_font(28, bold=True)
    brand_label = "GUESS IT" if language == "en" else "TAHMİN ET"
    _pill(draw, (140, 56), brand_label, brand_font, (32, 46, 86, 240), GOLD, (*GOLD, 235))

    # Top-right score promise.
    score_font = load_font(32, bold=True)
    _pill(draw, (THUMB_WIDTH - 160, 56), "3 / 3", score_font, (255, 214, 70, 245), DARK)

    # The hook: the biggest text on the frame.
    hook_lines, hook_font, line_h = fit_text(
        draw,
        hook.upper(),
        max_w=THUMB_WIDTH - 220,
        max_lines=3,
        start_size=86,
        min_size=38,
        bold=True,
    )
    block_h = line_h * len(hook_lines)
    y = 268 - block_h // 2 + line_h // 2
    for line in hook_lines:
        draw_text_shadow(draw, (THUMB_WIDTH // 2, y), line, hook_font, WHITE, shadow_offset=4)
        y += line_h

    # Series chip under the hook.
    if series:
        series_font = load_font(28, bold=True)
        _pill(draw, (THUMB_WIDTH // 2, 448), series, series_font, (30, 41, 59, 240), GOLD)

    # Bottom clue strip (never the answer itself).
    if answer_hint:
        strip_font = load_font(34, bold=True)
        strip_lines = wrap_text(draw, answer_hint.upper(), strip_font, THUMB_WIDTH - 220)[:1]
        draw.rounded_rectangle(
            (70, 546, THUMB_WIDTH - 70, 656),
            radius=28,
            fill=(16, 24, 50, 240),
            outline=(*GOLD, 220),
            width=4,
        )
        draw_text_shadow(
            draw,
            (THUMB_WIDTH // 2, 601),
            strip_lines[0],
            strip_font,
            GOLD_BRIGHT,
            shadow_offset=3,
        )

    return _save_jpeg(img.convert("RGB"), output_path)


def render_story_thumbnail(
    output_path: Path,
    hook: str,
    contact_name: str = "",
    teaser: str = "",
    first_message: str = "",
    reply_message: str = "",
    accent: tuple[int, int, int] = (16, 185, 129),
) -> Path:
    """Build a chat-screenshot style poster thumbnail for a Chat Story Short."""
    img = _base_canvas((12, 28, 36), (5, 9, 14))
    draw = ImageDraw.Draw(img, "RGBA")

    # Phone frame (placed below the banner so nothing is covered).
    phone = (300, 196, 980, 604)
    draw.rounded_rectangle(phone, radius=54, fill=(9, 17, 22, 255), outline=(60, 78, 92, 255), width=4)

    # Contact bar.
    draw.rounded_rectangle((300, 196, 980, 300), radius=54, fill=(31, 44, 52, 255))
    draw.rectangle((300, 262, 980, 300), fill=(31, 44, 52, 255))
    draw.ellipse((330, 222, 400, 292), fill=accent)
    name_font = load_font(28, bold=True)
    draw.text((416, 238), contact_name or "Bilinmeyen", font=name_font, fill=WHITE, anchor="lm")
    status_font = load_font(21, bold=False)
    draw.text((416, 270), "çevrimiçi", font=status_font, fill=MUTED, anchor="lm")

    # Message bubbles. They carry the teaser so the poster reads as a real
    # conversation instead of an empty phone mock-up.
    bubble_font = load_font(24, bold=False)
    incoming = ["..."]
    outgoing = ["..."]
    if first_message:
        # The opening lines are real content: they prove the story exists and
        # they do not spoil the twist (that only lands in the last bubble).
        incoming = [first_message.upper()[:36]]
    if reply_message:
        outgoing = [reply_message.upper()[:36]]

    def _bubble(box: tuple[int, int, int, int], text: str, fill: tuple[int, int, int, int], colour) -> None:
        draw.rounded_rectangle(box, radius=26, fill=fill)
        draw.text((box[0] + 28, (box[1] + box[3]) // 2), text, font=bubble_font, fill=colour, anchor="lm")

    _bubble((338, 322, 812, 378), incoming[0], (32, 44, 51, 255), MUTED)
    _bubble((486, 398, 942, 454), outgoing[0], (0, 92, 75, 255), (241, 245, 249))
    _bubble((338, 474, 620, 530), "...", (32, 44, 51, 255), MUTED)

    # Input bar so the phone does not end in an empty void.
    draw.rounded_rectangle((338, 546, 942, 592), radius=23, fill=(31, 44, 52, 255))
    draw.text((366, 569), "Mesaj yaz...", font=load_font(19, bold=False), fill=(120, 135, 150), anchor="lm")
    draw.ellipse((884, 552, 930, 588), fill=accent)

    # Hook banner across the top of the frame (outside the phone).
    banner_h = 152
    draw.rounded_rectangle(
        (60, 26, THUMB_WIDTH - 60, 26 + banner_h),
        radius=32,
        fill=(30, 41, 59, 250),
        outline=(*GOLD, 235),
        width=4,
    )
    hook_lines, hook_font, line_h = fit_text(
        draw,
        hook.upper(),
        max_w=THUMB_WIDTH - 200,
        max_lines=2,
        start_size=58,
        min_size=30,
        bold=True,
    )
    y = 26 + banner_h // 2 - (line_h * len(hook_lines)) // 2 + line_h // 2
    for line in hook_lines:
        draw_text_shadow(draw, (THUMB_WIDTH // 2, y), line, hook_font, GOLD, shadow_offset=4)
        y += line_h

    # Bottom teaser line, inside a band so it never sits on the phone.
    if teaser:
        teaser_font = load_font(30, bold=True)
        teaser_lines = wrap_text(draw, teaser.upper(), teaser_font, THUMB_WIDTH - 200)[:1]
        if teaser_lines:
            draw.rounded_rectangle(
                (60, 626, THUMB_WIDTH - 60, 700),
                radius=24,
                fill=(30, 41, 59, 250),
                outline=(*GOLD, 220),
                width=3,
            )
            draw_text_shadow(
                draw,
                (THUMB_WIDTH // 2, 663),
                teaser_lines[0],
                teaser_font,
                WHITE,
                shadow_offset=3,
            )

    return _save_jpeg(img.convert("RGB"), output_path)


# The words on the thumbnail belong to the channel they are published
# on. An English channel with a Turkish line under the headline sends
# the viewer away before they read anything.
DATA_THUMBNAIL_WORDS = {
    "tr": ("VERİ", "SAYILARLA GERÇEKLER"),
    "en": ("DATA", "FACTS WITH NUMBERS"),
}


def render_data_thumbnail(
    output_path: Path,
    title: str,
    accent: tuple[int, int, int] = (56, 189, 248),
    language: str = "tr",
) -> Path:
    """Build a poster thumbnail for a "Veri Short" (data/science) Short."""
    brand, strip = DATA_THUMBNAIL_WORDS.get(language, DATA_THUMBNAIL_WORDS["tr"])
    img = _base_canvas((12, 26, 48), (6, 10, 20))

    # Accent glow behind the headline.
    glow = Image.new("L", (THUMB_WIDTH, THUMB_HEIGHT), 0)
    gd = ImageDraw.Draw(glow)
    gd.ellipse((240, -200, 1040, 600), fill=72)
    glow = glow.filter(ImageFilter.GaussianBlur(radius=130))
    img = Image.composite(Image.new("RGB", (THUMB_WIDTH, THUMB_HEIGHT), (14, 74, 130)), img, glow)
    draw = ImageDraw.Draw(img, "RGBA")

    # Brand pill.
    brand_font = load_font(28, bold=True)
    _pill(draw, (150, 56), brand, brand_font, (32, 46, 86, 240), accent, (*accent, 235))

    # "SHORTS" pill on the right.
    shorts_font = load_font(28, bold=True)
    _pill(draw, (THUMB_WIDTH - 160, 56), "SHORTS", shorts_font, (255, 214, 70, 245), DARK)

    # Headline.
    title_lines, title_font, line_h = fit_text(
        draw,
        title.upper(),
        max_w=THUMB_WIDTH - 200,
        max_lines=3,
        start_size=88,
        min_size=40,
        bold=True,
    )
    block_h = line_h * len(title_lines)
    y = 300 - block_h // 2 + line_h // 2
    for i, line in enumerate(title_lines):
        colour = (255, 255, 255) if i % 2 == 0 else (186, 230, 253)
        draw_text_shadow(draw, (THUMB_WIDTH // 2, y), line, title_font, colour, shadow_offset=4)
        y += line_h

    # Underline bar.
    bar_y = 300 + block_h // 2 + 42
    draw.rounded_rectangle(
        (THUMB_WIDTH // 2 - 150, bar_y, THUMB_WIDTH // 2 + 150, bar_y + 12),
        radius=6,
        fill=(*accent, 240),
    )

    # Bottom strip.
    strip_font = load_font(32, bold=True)
    draw.rounded_rectangle(
        (70, 556, THUMB_WIDTH - 70, 656),
        radius=28,
        fill=(14, 24, 48, 240),
        outline=(*accent, 210),
        width=4,
    )
    draw_text_shadow(
        draw,
        (THUMB_WIDTH // 2, 606),
        strip,
        strip_font,
        (186, 230, 253),
        shadow_offset=3,
    )

    return _save_jpeg(img.convert("RGB"), output_path)
