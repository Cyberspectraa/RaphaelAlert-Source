"""Generate Raphael's official application icon from deterministic geometry.

This is the canonical source for the app icon. It intentionally uses only
hand-authored Pillow drawing primitives: no image-generation model, downloaded
artwork, font glyphs, or third-party branding.

Outputs:
    assets/raphael_icon.png  - 512px runtime/tray/window asset
    assets/raphael.ico      - Windows multi-resolution executable/installer icon
"""
from __future__ import annotations

import math
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter


ROOT = Path(__file__).resolve().parents[1]
ASSETS = ROOT / "assets"
PNG_PATH = ASSETS / "raphael_icon.png"
ICO_PATH = ASSETS / "raphael.ico"

SOURCE_SIZE = 1024
OUTPUT_SIZE = 512
ICO_SIZES = ((16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256))


def _arc(draw, box, start, end, color, width):
    draw.arc(box, start=start, end=end, fill=color, width=width)


def _glow_ring(size, cx, cy, radius, width, color, blur):
    layer = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(layer)
    draw.ellipse(
        (cx-radius, cy-radius, cx+radius, cy+radius),
        outline=color,
        width=width,
    )
    return layer.filter(ImageFilter.GaussianBlur(blur))


def render_icon(size: int = OUTPUT_SIZE) -> Image.Image:
    """Render the official Raphael emblem at *size* pixels."""
    s = SOURCE_SIZE
    cx = cy = s // 2
    image = Image.new("RGBA", (s, s), (0, 0, 0, 0))

    # A contained dark tile keeps the mark readable on both light and dark
    # Windows taskbars/desktops while preserving rounded transparent corners.
    tile = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    draw = ImageDraw.Draw(tile)
    margin = 64
    draw.rounded_rectangle(
        (margin, margin, s-margin, s-margin),
        radius=190,
        fill=(6, 18, 27, 255),
        outline=(20, 54, 69, 255),
        width=12,
    )
    draw.rounded_rectangle(
        (margin+18, margin+18, s-margin-18, s-margin-18),
        radius=170,
        outline=(8, 35, 48, 255),
        width=4,
    )
    image = Image.alpha_composite(image, tile)

    cyan = (92, 232, 245, 255)
    cyan_bright = (168, 249, 255, 255)
    amber = (255, 176, 65, 255)
    white = (245, 254, 255, 255)

    for radius, width, color, blur in (
        (330, 14, (42, 205, 235, 130), 30),
        (258, 12, (255, 157, 52, 110), 26),
        (110, 18, (101, 240, 255, 150), 32),
    ):
        image = Image.alpha_composite(
            image,
            _glow_ring(s, cx, cy, radius, width, color, blur),
        )

    draw = ImageDraw.Draw(image)

    # Broken cyan seal ring.
    radius = 332
    box = (cx-radius, cy-radius, cx+radius, cy+radius)
    for start, end in ((8, 82), (98, 172), (188, 262), (278, 352)):
        _arc(draw, box, start, end, cyan_bright, 18)

    # Quiet secondary ring.
    radius = 294
    box = (cx-radius, cy-radius, cx+radius, cy+radius)
    for start, end in ((18, 72), (108, 162), (198, 252), (288, 342)):
        _arc(draw, box, start, end, (58, 153, 177, 255), 8)

    # Amber energy ring and four cardinal links.
    radius = 238
    box = (cx-radius, cy-radius, cx+radius, cy+radius)
    for start, end in ((2, 88), (92, 178), (182, 268), (272, 358)):
        _arc(draw, box, start, end, amber, 14)

    for degrees, color in ((0, cyan), (90, amber), (180, cyan), (270, amber)):
        angle = math.radians(degrees)
        p1 = (cx + math.cos(angle)*250, cy + math.sin(angle)*250)
        p2 = (cx + math.cos(angle)*185, cy + math.sin(angle)*185)
        draw.line((p1, p2), fill=color, width=16)

    # Voice waveform: this ties the icon to Raphael Alert rather than making it
    # a generic magic-circle logo.
    waveform = []
    for x in range(-210, 211, 15):
        envelope = 1.0 - abs(x) / 230.0
        y = math.sin((x + 210) / 420.0 * math.pi * 5.0) * 55.0 * envelope
        waveform.append((cx + x, cy + y))
    draw.line(waveform, fill=(4, 30, 40, 255), width=22, joint="curve")
    draw.line(waveform, fill=cyan, width=10, joint="curve")
    middle = [point for point in waveform if abs(point[0] - cx) < 95]
    draw.line(middle, fill=amber, width=8, joint="curve")

    # Central seal/core. The geometry deliberately avoids letters so the icon
    # remains legible at 16px and does not belong to any single persona.
    diamond = []
    for degrees in (0, 90, 180, 270):
        angle = math.radians(degrees - 45)
        diamond.append((cx + math.cos(angle)*126, cy + math.sin(angle)*126))
    draw.polygon(diamond, outline=(5, 34, 44, 255), width=26)
    draw.polygon(diamond, outline=white, width=10)
    draw.ellipse(
        (cx-82, cy-82, cx+82, cy+82),
        fill=(7, 33, 43, 255),
        outline=cyan_bright,
        width=14,
    )

    star = []
    for index in range(8):
        degrees = -90 + index*45
        radius = 58 if index % 2 == 0 else 22
        angle = math.radians(degrees)
        star.append((cx + math.cos(angle)*radius, cy + math.sin(angle)*radius))
    draw.polygon(star, fill=white)
    draw.ellipse((cx-15, cy-15, cx+15, cy+15), fill=amber)

    # Sparse instrument-like ticks survive resizing better than rune text.
    for index in range(24):
        if index % 6 == 0:
            continue
        angle = math.radians(index * 15)
        p1 = (cx + math.cos(angle)*368, cy + math.sin(angle)*368)
        p2 = (cx + math.cos(angle)*382, cy + math.sin(angle)*382)
        draw.line((p1, p2), fill=(55, 128, 149, 255), width=5)

    if size == SOURCE_SIZE:
        return image
    return image.resize((size, size), Image.Resampling.LANCZOS)


def main() -> None:
    ASSETS.mkdir(parents=True, exist_ok=True)
    icon = render_icon(OUTPUT_SIZE)
    icon.save(PNG_PATH, format="PNG", optimize=True)
    icon.save(ICO_PATH, format="ICO", sizes=ICO_SIZES)
    print(f"Generated {PNG_PATH.relative_to(ROOT)}")
    print(f"Generated {ICO_PATH.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
