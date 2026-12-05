"""Cover images for e-readers (E11): normalization and the full-screen cover page.

Kindle and Kobo are picky about covers. A cover shows reliably in the library and on the lock
screen when it is a baseline (not progressive) RGB JPEG or a PNG without transparency, carries
no EXIF block, and is not larger than the screens it is shown on. :func:`prepare_cover` checks
an image and re-encodes it only when one of those rules is broken.

:func:`cover_page` is the XHTML page that shows the cover: an SVG wrapper whose ``viewBox`` is
the image size and ``preserveAspectRatio="xMidYMid meet"``, so the cover fills the screen
without being cropped or distorted (the markup Sigil and calibre use).
"""

from __future__ import annotations

import io
import logging
from dataclasses import dataclass
from typing import Literal

from PIL import Image, ImageOps, UnidentifiedImageError

logger = logging.getLogger(__name__)

MAX_WIDTH = 1600
MAX_HEIGHT = 2560
"""Covers are scaled down to fit this box (Amazon's recommended 1:1.6 cover size)."""
JPEG_QUALITY = 90
MAX_PIXELS = 60_000_000
"""Images above this size are refused instead of decoded (decompression bombs)."""

RASTER_MEDIA_TYPES: dict[str, str] = {
    "JPEG": "image/jpeg",
    "PNG": "image/png",
}
EXTENSIONS: dict[str, str] = {"image/jpeg": ".jpg", "image/png": ".png"}

CoverFormat = Literal["image/jpeg", "image/png"]


class CoverError(ValueError):
    """The data is not an image that can be used as a cover."""


@dataclass(frozen=True)
class PreparedCover:
    data: bytes
    media_type: CoverFormat
    width: int
    height: int
    reencoded: bool
    """``False`` when ``data`` is the input, unchanged."""


def _open(data: bytes) -> Image.Image:
    try:
        image = Image.open(io.BytesIO(data))
        if image.width * image.height > MAX_PIXELS:
            raise CoverError(f"the image is too large ({image.width}x{image.height} pixels)")
        image.load()
    except (UnidentifiedImageError, OSError, Image.DecompressionBombError) as exc:
        raise CoverError(f"not a readable image: {exc}") from exc
    return image


def _has_alpha(image: Image.Image) -> bool:
    return image.mode in ("RGBA", "LA", "PA") or (
        image.mode == "P" and "transparency" in image.info
    )


def _problems(image: Image.Image) -> list[str]:
    """Why ``image`` must be re-encoded (empty when it can be used as it is)."""
    problems: list[str] = []
    if image.format not in RASTER_MEDIA_TYPES:
        problems.append(f"format {image.format}")
    if image.mode not in ("RGB", "L"):
        problems.append(f"mode {image.mode}")
    if image.format == "JPEG" and (image.info.get("progressive") or image.info.get("progression")):
        problems.append("progressive JPEG")
    if "exif" in image.info:
        problems.append("EXIF data")
    if image.width > MAX_WIDTH or image.height > MAX_HEIGHT:
        problems.append(f"size {image.width}x{image.height}")
    return problems


def _flatten(image: Image.Image) -> Image.Image:
    """RGB (or grayscale) without transparency: transparent areas become white."""
    if _has_alpha(image):
        rgba = image.convert("RGBA")
        background = Image.new("RGB", rgba.size, (255, 255, 255))
        background.paste(rgba, mask=rgba.getchannel("A"))
        return background
    if image.mode in ("RGB", "L"):
        return image
    return image.convert("RGB")


def prepare_cover(data: bytes, *, normalize: bool = True) -> PreparedCover:
    """Check a cover image and, with ``normalize``, re-encode it if e-readers could choke on it.

    The re-encoded image is a baseline JPEG (quality 90) without EXIF, turned upright
    according to its EXIF orientation, flattened on white and scaled down to fit
    1600x2560. Raises :class:`CoverError` when ``data`` is not a raster image Pillow reads
    (SVG covers are handled by the caller).
    """
    image = _open(data)
    problems = _problems(image)
    if not normalize or not problems:
        if image.format not in RASTER_MEDIA_TYPES:
            raise CoverError(f"unsupported cover format {image.format}")
        media_type: CoverFormat = "image/jpeg" if image.format == "JPEG" else "image/png"
        return PreparedCover(data, media_type, image.width, image.height, reencoded=False)
    logger.info("re-encoding the cover (%s)", ", ".join(problems))
    upright = ImageOps.exif_transpose(image)
    flat = _flatten(upright)
    flat.thumbnail((MAX_WIDTH, MAX_HEIGHT), Image.Resampling.LANCZOS)
    out = io.BytesIO()
    flat.save(out, format="JPEG", quality=JPEG_QUALITY, optimize=True, progressive=False)
    return PreparedCover(out.getvalue(), "image/jpeg", flat.width, flat.height, reencoded=True)


def image_size(data: bytes) -> tuple[int, int] | None:
    """Width and height of a raster image, or ``None`` if it cannot be read."""
    try:
        image = _open(data)
    except CoverError:
        return None
    return image.width, image.height


def cover_page(
    *,
    image_href: str,
    width: int,
    height: int,
    language: str,
    title: str,
    epub3: bool,
) -> bytes:
    """A complete XHTML document that shows the cover full-screen."""
    from xml.sax.saxutils import escape, quoteattr

    lang = quoteattr(language)
    if epub3:
        doctype = "<!DOCTYPE html>"
        html_open = (
            '<html xmlns="http://www.w3.org/1999/xhtml" '
            f'xmlns:epub="http://www.idpf.org/2007/ops" xml:lang={lang} lang={lang}>'
        )
        charset = '  <meta charset="utf-8"/>\n'
        body_open = '<body epub:type="cover">'
    else:
        doctype = (
            '<!DOCTYPE html PUBLIC "-//W3C//DTD XHTML 1.1//EN" '
            '"http://www.w3.org/TR/xhtml11/DTD/xhtml11.dtd">'
        )
        html_open = f'<html xmlns="http://www.w3.org/1999/xhtml" xml:lang={lang}>'
        charset = ""
        body_open = "<body>"
    return (
        '<?xml version="1.0" encoding="utf-8"?>\n'
        f"{doctype}\n"
        f"{html_open}\n"
        "<head>\n"
        f"{charset}"
        f"  <title>{escape(title)}</title>\n"
        '  <style type="text/css">\n'
        "    @page { margin: 0; padding: 0; }\n"
        "    html, body { margin: 0; padding: 0; height: 100%; text-align: center; }\n"
        "    div.obt-cover { margin: 0; padding: 0; height: 100%; }\n"
        "    div.obt-cover svg { display: block; margin: 0 auto; }\n"
        "  </style>\n"
        "</head>\n"
        f"{body_open}\n"
        f'  <div class="obt-cover">\n'
        '    <svg xmlns="http://www.w3.org/2000/svg" '
        'xmlns:xlink="http://www.w3.org/1999/xlink" version="1.1" width="100%" height="100%" '
        f'viewBox="0 0 {width} {height}" preserveAspectRatio="xMidYMid meet">\n'
        f'      <image width="{width}" height="{height}" xlink:href={quoteattr(image_href)}/>\n'
        "    </svg>\n"
        "  </div>\n"
        "</body>\n"
        "</html>\n"
    ).encode()


__all__ = [
    "EXTENSIONS",
    "MAX_HEIGHT",
    "MAX_WIDTH",
    "CoverError",
    "PreparedCover",
    "cover_page",
    "image_size",
    "prepare_cover",
]
