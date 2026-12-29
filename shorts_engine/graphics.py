"""Shared Pillow drawing helpers (fonts, gradients, auto-fit text).

Kept dependency-free (Pillow only) so both the video renderers and the
thumbnail generator can use the exact same typography and palette.
"""

from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont

_FONT_CANDIDATES_BOLD: tuple[str, ...] = (
    "C:/Windows/Fonts/segoeuib.ttf",
    "C:/Windows/Fonts/arialbd.ttf",
    "C:/Windows/Fonts/calibrib.ttf",
    "C:/Windows/Fonts/impact.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
    "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
)

_FONT_CANDIDATES_REGULAR: tuple[str, ...] = (
    "C:/Windows/Fonts/segoeui.ttf",
    "C:/Windows/Fonts/arial.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
    "/System/Library/Fonts/Supplemental/Arial.ttf",
)

_font_cache: dict[tuple[int, bool], ImageFont.FreeTypeFont | ImageFont.ImageFont] = {}


def load_font(size: int, bold: bool = True) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    """Return a cached TrueType font, falling back to PIL's default font."""
    key = (int(size), bool(bold))
    cached = _font_cache.get(key)
    if cached is not None:
        return cached

    candidates = _FONT_CANDIDATES_BOLD if bold else _FONT_CANDIDATES_REGULAR
    font: ImageFont.FreeTypeFont | ImageFont.ImageFont = ImageFont.load_default()
    for candidate in candidates:
        if Path(candidate).is_file():
            try:
                font = ImageFont.truetype(candidate, size=size)
                break
            except OSError:
                continue
    _font_cache[key] = font
    return font


def text_width(draw: ImageDraw.ImageDraw, text: str, font: ImageFont.ImageFont) -> float:
    """Width of a single line in pixels."""
    return draw.textlength(text, font=font)


def wrap_text(
    draw: ImageDraw.ImageDraw,
    text: str,
    font: ImageFont.ImageFont,
    max_w: int,
) -> list[str]:
    """Greedy word wrap that also breaks words longer than ``max_w``."""
    words = text.split()
    if not words:
        return [""]

    lines: list[str] = []
    current = ""
    for word in words:
        probe = f"{current} {word}".strip()
        if text_width(draw, probe, font) <= max_w or not current:
            current = probe
        else:
            lines.append(current)
            current = word
    if current:
        lines.append(current)

    # Hard-break any single word that still overflows.
    broken: list[str] = []
    for line in lines:
        if text_width(draw, line, font) <= max_w:
            broken.append(line)
            continue
        chunk = ""
        for ch in line:
            probe = chunk + ch
            if text_width(draw, probe, font) > max_w and chunk:
                broken.append(chunk)
                chunk = ch
            else:
                chunk = probe
        if chunk:
            broken.append(chunk)
    return broken or [""]


def fit_text(
    draw: ImageDraw.ImageDraw,
    text: str,
    max_w: int,
    max_lines: int,
    start_size: int,
    min_size: int = 24,
    bold: bool = True,
    line_spacing: float = 1.15,
) -> tuple[list[str], ImageFont.FreeTypeFont | ImageFont.ImageFont, int]:
    """Shrink a font until the wrapped text fits ``max_w`` x ``max_lines``.

    Returns the wrapped lines, the chosen font and the line height in px.
    """
    size = int(start_size)
    while size >= min_size:
        font = load_font(size, bold=bold)
        lines = wrap_text(draw, text, font, max_w)
        if len(lines) <= max_lines:
            line_h = int(size * line_spacing)
            return lines, font, line_h
        size = int(size * 0.9)

    font = load_font(min_size, bold=bold)
    lines = wrap_text(draw, text, font, max_w)[:max_lines]
    return lines, font, int(min_size * line_spacing)


def draw_text_shadow(
    draw: ImageDraw.ImageDraw,
    xy: tuple[float, float],
    text: str,
    font: ImageFont.FreeTypeFont | ImageFont.ImageFont,
    fill: tuple[int, int, int] | tuple[int, int, int, int],
    anchor: str = "mm",
    shadow_offset: int = 3,
    shadow_color: tuple[int, int, int, int] = (0, 0, 0, 175),
) -> None:
    """Draw text with a soft drop shadow so it stays readable on any art."""
    draw.text(
        (xy[0] + shadow_offset, xy[1] + shadow_offset),
        text,
        font=font,
        fill=shadow_color,
        anchor=anchor,
    )
    draw.text(xy, text, font=font, fill=fill, anchor=anchor)


def vertical_gradient(
    width: int,
    height: int,
    top: tuple[int, int, int],
    bottom: tuple[int, int, int],
) -> Image.Image:
    """Build a smooth top-to-bottom RGB gradient."""
    grad = Image.new("RGB", (1, height))
    px = grad.load()
    for y in range(height):
        t = y / max(1, height - 1)
        px[0, y] = (
            int(top[0] + (bottom[0] - top[0]) * t),
            int(top[1] + (bottom[1] - top[1]) * t),
            int(top[2] + (bottom[2] - top[2]) * t),
        )
    return grad.resize((width, height), Image.Resampling.BILINEAR)


def radial_glow(
    size: tuple[int, int],
    center: tuple[int, int],
    radius: int,
    color: tuple[int, int, int],
    max_alpha: int = 90,
) -> Image.Image:
    """Return an RGBA layer with a soft circular glow."""
    layer = Image.new("RGBA", size, (0, 0, 0, 0))
    draw = ImageDraw.Draw(layer)
    steps = 14
    for i in range(steps, 0, -1):
        r = radius * i / steps
        alpha = int(max_alpha * (1 - i / steps) ** 2)
        draw.ellipse(
            (
                center[0] - r,
                center[1] - r,
                center[0] + r,
                center[1] + r,
            ),
            fill=(*color, alpha),
        )
    return layer.filter(ImageFilter.GaussianBlur(radius=radius // 6))
