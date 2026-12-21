# -*- coding: utf-8 -*-
"""Generate Prisvest monochrome icon.ico (2048x2048 -> 1024x1024 crisp Swiss-minimalist vector)."""
import os
import sys
from PIL import Image, ImageDraw

OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "icon.ico")
S = 2048  # 2x supersample for razor-sharp edges


def _pt(x, y):
    scale = S / 64.0
    return (x * scale, y * scale)


def build_icon():
    img = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)

    # Squircle base
    margin = int(2.6 * (S / 64.0))
    radius = int(14.0 * (S / 64.0))
    d.rounded_rectangle(
        (margin, margin, S - margin, S - margin),
        radius=radius,
        fill=(10, 10, 12, 255),
        outline=(255, 255, 255, 40),
        width=max(2, int(0.8 * (S / 64.0))),
    )

    # 1. Folded right wing (behind main arm)
    d.polygon(
        [_pt(31.5, 15.5), _pt(40.2, 31.0), _pt(35.4, 38.2), _pt(28.8, 26.8)],
        fill=(113, 113, 122, 255),
    )
    # 2. Main left ascending ribbon (on top)
    d.polygon(
        [_pt(13.0, 49.0), _pt(31.5, 15.5), _pt(36.2, 24.0), _pt(22.4, 49.0)],
        fill=(255, 255, 255, 255),
    )
    # 3. Bottom-right prism wedge - left facet
    d.polygon(
        [_pt(27.4, 49.0), _pt(31.8, 41.0), _pt(38.2, 41.0), _pt(42.4, 49.0)],
        fill=(161, 161, 170, 255),
    )
    # 4. Bottom-right prism wedge - right ascending peak
    d.polygon(
        [_pt(38.2, 41.0), _pt(42.8, 34.4), _pt(50.6, 49.0), _pt(42.4, 49.0)],
        fill=(244, 244, 245, 255),
    )

    return img.resize((1024, 1024), Image.Resampling.LANCZOS)


if __name__ == "__main__":
    im = build_icon()
    im.save(OUT, format="ICO", sizes=[(256, 256), (128, 128), (64, 64), (48, 48), (32, 32), (24, 24), (16, 16)])
    print(f"generated {OUT} ({os.path.getsize(OUT)} bytes)")
    if len(sys.argv) > 1 and sys.argv[1] == "--preview":
        im.resize((256, 256), Image.Resampling.LANCZOS).save(sys.argv[2])
