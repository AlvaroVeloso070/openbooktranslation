"""Draw the app icons for the desktop shortcuts (E14-2) from the web UI's favicon design.

Usage::

    uv run python scripts/make_icons.py

Writes ``src/openbooktranslation/assets/icons/``: PNGs for the Linux hicolor theme (16 to 512
pixels), ``openbooktranslation.icns`` (macOS) and ``openbooktranslation.ico`` (Windows). The
generated files are committed; run this again only when the design changes.

The design is ``web/public/favicon.svg``: a book with a darker spine and three text lines, on a
32-unit grid. It is drawn at 1024 pixels and scaled down, so small sizes stay smooth.
"""

from __future__ import annotations

import sys
from pathlib import Path

from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "src" / "openbooktranslation" / "assets" / "icons"
NAME = "openbooktranslation"
PNG_SIZES = (16, 32, 48, 64, 128, 256, 512)
ICO_SIZES = (16, 24, 32, 48, 64, 128, 256)
MASTER = 1024

COVER = (0x8B, 0x7B, 0xC4, 255)
SPINE = (0x6C, 0x5C, 0xA3, 255)
LINES = (0xF1, 0xEC, 0xFF, 255)


def draw_master(size: int = MASTER) -> Image.Image:
    """The icon at ``size`` pixels (the favicon's 32-unit grid scaled up)."""
    unit = size / 32
    image = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)

    def box(x: float, y: float, w: float, h: float) -> tuple[float, float, float, float]:
        return (x * unit, y * unit, (x + w) * unit, (y + h) * unit)

    draw.rounded_rectangle(box(5, 3, 22, 26), radius=3 * unit, fill=COVER)
    draw.rounded_rectangle(box(5, 3, 4, 26), radius=2 * unit, fill=SPINE)
    width = 2 * unit
    for x1, y, x2 in ((14, 11, 23), (14, 15, 23), (14, 19, 20)):
        draw.line([(x1 * unit, y * unit), (x2 * unit, y * unit)], fill=LINES, width=round(width))
        for x in (x1, x2):  # round caps
            r = width / 2
            draw.ellipse((x * unit - r, y * unit - r, x * unit + r, y * unit + r), fill=LINES)
    return image


def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    master = draw_master()
    for size in PNG_SIZES:
        master.resize((size, size), Image.Resampling.LANCZOS).save(
            OUT / f"{NAME}-{size}.png", optimize=True
        )
    master.save(OUT / f"{NAME}.icns")
    master.resize((256, 256), Image.Resampling.LANCZOS).save(
        OUT / f"{NAME}.ico", sizes=[(s, s) for s in ICO_SIZES]
    )
    for path in sorted(OUT.iterdir()):
        print(f"wrote {path.relative_to(ROOT)} ({path.stat().st_size} bytes)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
