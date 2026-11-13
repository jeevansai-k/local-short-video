"""Mock keyframes: procedural placeholder images rendered with Pillow."""

from __future__ import annotations

import random
import textwrap
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter

from .fonts import load_font


def _lerp(a: tuple[int, int, int], b: tuple[int, int, int], t: float) -> tuple[int, int, int]:
    return tuple(int(a[i] + (b[i] - a[i]) * t) for i in range(3))  # type: ignore[return-value]


def _shift(c: tuple[int, int, int], amount: int) -> tuple[int, int, int]:
    return tuple(max(0, min(255, v + amount)) for v in c)  # type: ignore[return-value]


def render_mock_keyframe(
    out_path: Path,
    width: int,
    height: int,
    *,
    scene_index: int,
    scene_count: int,
    prompt: str,
    style: str = "",
    seed: int = 0,
    palette: list[tuple[int, int, int]] | None = None,
    label: str = "MOCK",
) -> Path:
    rng = random.Random(seed * 7919 + scene_index)
    pal = palette or [(30, 40, 80), (200, 110, 70)]
    top = _shift(tuple(pal[0]), rng.randint(-20, 20))  # type: ignore[arg-type]
    bottom = _shift(tuple(pal[1 % len(pal)]), rng.randint(-25, 25))  # type: ignore[arg-type]

    img = Image.new("RGB", (width, height))
    px = ImageDraw.Draw(img)
    for y in range(height):
        px.line([(0, y), (width, y)], fill=_lerp(top, bottom, (y / height) ** 1.2))

    # stars / particles
    for _ in range(int(width * height / 9000)):
        x, y = rng.randrange(width), rng.randrange(int(height * 0.55))
        r = rng.choice((1, 1, 1, 2))
        px.ellipse([x - r, y - r, x + r, y + r], fill=_shift(top, 120 + rng.randint(0, 80)))

    # sun / moon
    cx, cy = rng.randint(int(width * 0.2), int(width * 0.8)), rng.randint(int(height * 0.38), int(height * 0.5))
    rad = rng.randint(int(width * 0.08), int(width * 0.16))
    glow = Image.new("L", (width, height), 0)
    ImageDraw.Draw(glow).ellipse([cx - rad * 2, cy - rad * 2, cx + rad * 2, cy + rad * 2], fill=90)
    glow = glow.filter(ImageFilter.GaussianBlur(rad // 2 + 1))
    img.paste(_shift(bottom, 90), mask=glow)
    px.ellipse([cx - rad, cy - rad, cx + rad, cy + rad], fill=_shift(bottom, 120))

    # layered mountain silhouettes
    for layer in range(4):
        base_y = int(height * (0.55 + layer * 0.1))
        color = _lerp(_shift(top, -10), (8, 8, 12), 0.35 + layer * 0.18)
        pts = [(0, height)]
        x = 0
        y = base_y
        while x <= width:
            pts.append((x, y))
            x += rng.randint(width // 14, width // 6)
            y = base_y + rng.randint(-int(height * 0.08), int(height * 0.05))
        pts.append((width, y))
        pts.append((width, height))
        px.polygon(pts, fill=color)

    # text card
    s = width / 1080.0
    big = load_font(int(120 * s), bold=True)
    mid = load_font(int(38 * s), bold=True)
    small = load_font(int(30 * s), bold=False)
    card = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    cd = ImageDraw.Draw(card)
    margin = int(60 * s)
    box_top = int(height * 0.06)
    lines = textwrap.wrap(prompt, max(18, int(40 * width / 1080)))[:5]
    box_bottom = box_top + int((200 + 48 * len(lines) + (50 if style else 0)) * s)
    cd.rounded_rectangle([margin, box_top, width - margin, box_bottom], radius=int(28 * s), fill=(0, 0, 0, 120))
    img = Image.alpha_composite(img.convert("RGBA"), card)
    d = ImageDraw.Draw(img)
    d.text((margin + int(30 * s), box_top + int(24 * s)), f"SCENE {scene_index:02d}/{scene_count:02d}",
           font=big, fill=(255, 255, 255, 255))
    y = box_top + int(170 * s)
    for line in lines:
        d.text((margin + int(30 * s), y), line, font=mid, fill=(235, 235, 235, 255))
        y += int(48 * s)
    if style:
        d.text((margin + int(30 * s), y + int(10 * s)), textwrap.shorten(style, 60), font=small,
               fill=(200, 200, 210, 255))
    d.text((width - margin - int(150 * s), box_bottom + int(16 * s)), label, font=mid, fill=(255, 255, 255, 200))
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    img.convert("RGB").save(out_path, "PNG", optimize=False)
    return out_path
