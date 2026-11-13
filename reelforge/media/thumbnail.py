"""Thumbnail/cover image: keyframe + title text overlay."""

from __future__ import annotations

import textwrap
from pathlib import Path

from PIL import Image, ImageDraw, ImageOps

from .fonts import load_font


def make_thumbnail(source: Path, out_path: Path, text: str, width: int, height: int,
                   font_path: str | None = None) -> Path:
    img = Image.open(source).convert("RGB")
    img = ImageOps.fit(img, (width, height), method=Image.Resampling.LANCZOS)
    # darken the lower part for legibility
    shade = Image.new("L", (1, 256))
    for i in range(256):
        shade.putpixel((0, i), int(max(0, (i - 110)) * 1.4) if i > 110 else 0)
    shade = shade.resize((width, height))
    black = Image.new("RGB", (width, height), (0, 0, 0))
    img = Image.composite(black, img, shade)
    text = (text or "").strip()
    if text:
        d = ImageDraw.Draw(img)
        s = width / 1080.0
        size = int(118 * s)
        font = load_font(size, bold=True, path=font_path)
        lines = textwrap.wrap(text.upper(), 14)[:4]
        line_h = int(size * 1.12)
        y = int(height * 0.70) - (len(lines) * line_h) // 2
        for line in lines:
            bbox = d.textbbox((0, 0), line, font=font, stroke_width=int(8 * s))
            w = bbox[2] - bbox[0]
            d.text(((width - w) // 2, y), line, font=font, fill=(255, 255, 255), stroke_width=int(8 * s),
                   stroke_fill=(0, 0, 0))
            y += line_h
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    img.save(out_path, "JPEG", quality=90, optimize=True)
    return out_path
