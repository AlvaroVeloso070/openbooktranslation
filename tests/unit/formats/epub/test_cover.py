"""Cover images for e-readers: when they are re-encoded, and the full-screen cover page."""

from __future__ import annotations

import io

import pytest
from lxml import etree
from PIL import Image

from openbooktranslation.formats.epub.cover import (
    MAX_HEIGHT,
    MAX_WIDTH,
    CoverError,
    cover_page,
    image_size,
    prepare_cover,
)
from openbooktranslation.xmlutil import XHTML_NS


def make_image(
    size: tuple[int, int] = (400, 640),
    *,
    mode: str = "RGB",
    fmt: str = "JPEG",
    color: object = (200, 30, 30),
    **save: object,
) -> bytes:
    image = Image.new(mode, size, color)  # type: ignore[arg-type]
    out = io.BytesIO()
    image.save(out, format=fmt, **save)
    return out.getvalue()


def opened(data: bytes) -> Image.Image:
    image = Image.open(io.BytesIO(data))
    image.load()
    return image


def test_a_clean_baseline_jpeg_is_kept_byte_for_byte() -> None:
    data = make_image()
    prepared = prepare_cover(data)
    assert prepared.data == data
    assert not prepared.reencoded
    assert (prepared.media_type, prepared.width, prepared.height) == ("image/jpeg", 400, 640)


def test_a_clean_png_is_kept() -> None:
    data = make_image(fmt="PNG")
    prepared = prepare_cover(data)
    assert prepared.data == data
    assert prepared.media_type == "image/png"


def test_a_cmyk_jpeg_becomes_rgb() -> None:
    prepared = prepare_cover(make_image(mode="CMYK", color=(0, 80, 80, 0)))
    assert prepared.reencoded
    image = opened(prepared.data)
    assert (image.format, image.mode) == ("JPEG", "RGB")


def test_a_progressive_jpeg_becomes_baseline() -> None:
    prepared = prepare_cover(make_image(progressive=True))
    assert prepared.reencoded
    assert not opened(prepared.data).info.get("progressive")


def test_exif_is_removed_and_the_orientation_applied() -> None:
    exif = Image.Exif()
    exif[0x0112] = 6  # orientation: rotate 90° clockwise to display
    prepared = prepare_cover(make_image((400, 300), exif=exif.tobytes()))
    image = opened(prepared.data)
    assert prepared.reencoded
    assert "exif" not in image.info
    assert image.size == (300, 400)


def test_transparency_is_flattened_on_white() -> None:
    prepared = prepare_cover(make_image(mode="RGBA", fmt="PNG", color=(0, 0, 0, 0)))
    image = opened(prepared.data)
    assert prepared.media_type == "image/jpeg"
    assert image.mode == "RGB"
    assert image.getpixel((10, 10)) == (255, 255, 255)


def test_a_large_cover_is_scaled_down_keeping_its_ratio() -> None:
    prepared = prepare_cover(make_image((3200, 4000)))
    assert (prepared.width, prepared.height) == (MAX_WIDTH, 2000)
    assert opened(prepared.data).size == (MAX_WIDTH, 2000)


def test_a_tall_cover_fits_the_height() -> None:
    prepared = prepare_cover(make_image((1000, 5120)))
    assert (prepared.width, prepared.height) == (500, MAX_HEIGHT)


def test_a_wide_cover_fits_the_width() -> None:
    prepared = prepare_cover(make_image((4000, 1000)))
    assert (prepared.width, prepared.height) == (MAX_WIDTH, 400)


@pytest.mark.parametrize("fmt", ["WEBP", "GIF"])
def test_other_formats_become_jpeg(fmt: str) -> None:
    prepared = prepare_cover(make_image(fmt=fmt, mode="RGB" if fmt == "WEBP" else "P"))
    assert prepared.media_type == "image/jpeg"
    assert opened(prepared.data).format == "JPEG"


def test_without_normalize_the_image_is_only_checked() -> None:
    data = make_image(mode="CMYK", color=(0, 80, 80, 0))
    prepared = prepare_cover(data, normalize=False)
    assert prepared.data == data
    assert not prepared.reencoded


def test_without_normalize_a_format_readers_do_not_take_is_refused() -> None:
    with pytest.raises(CoverError, match="unsupported cover format WEBP"):
        prepare_cover(make_image(fmt="WEBP"), normalize=False)


@pytest.mark.parametrize(
    "data", [b"", b"not an image", b"<svg xmlns='http://www.w3.org/2000/svg'/>"]
)
def test_unreadable_data_is_refused(data: bytes) -> None:
    with pytest.raises(CoverError, match="not a readable image"):
        prepare_cover(data)
    assert image_size(data) is None


def test_huge_images_are_refused_before_decoding(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("openbooktranslation.formats.epub.cover.MAX_PIXELS", 100)
    with pytest.raises(CoverError, match="too large"):
        prepare_cover(make_image((20, 20)))


def test_image_size() -> None:
    assert image_size(make_image((123, 456), fmt="PNG")) == (123, 456)


@pytest.mark.parametrize("epub3", [True, False])
def test_the_cover_page_fills_the_screen_without_distortion(epub3: bool) -> None:
    data = cover_page(
        image_href="images/obt-cover.jpg",
        width=1600,
        height=2400,
        language="pt-BR",
        title="Três <Fábulas>",
        epub3=epub3,
    )
    assert data.startswith(b'<?xml version="1.0" encoding="utf-8"?>\n')
    root = etree.fromstring(data)
    assert root.get("{http://www.w3.org/XML/1998/namespace}lang") == "pt-BR"
    title = root.find(f"{{{XHTML_NS}}}head/{{{XHTML_NS}}}title")
    assert title is not None
    assert title.text == "Três <Fábulas>"
    svg = root.find(".//{http://www.w3.org/2000/svg}svg")
    assert svg is not None
    assert svg.get("viewBox") == "0 0 1600 2400"
    assert svg.get("preserveAspectRatio") == "xMidYMid meet"
    image = svg.find("{http://www.w3.org/2000/svg}image")
    assert image is not None
    assert image.get("{http://www.w3.org/1999/xlink}href") == "images/obt-cover.jpg"
    assert (image.get("width"), image.get("height")) == ("1600", "2400")
    assert (b"<!DOCTYPE html>" in data) is epub3
    assert (b'epub:type="cover"' in data) is epub3
