"""Exports: build, list, download (inline or attachment), name sanitizing."""

from __future__ import annotations

import zipfile
from io import BytesIO
from pathlib import Path
from urllib.parse import quote

import pypdf
import pytest
from PIL import Image

from openbooktranslation.formats.pdf_export import PdfRenderError
from openbooktranslation.pipeline.stages import rebuild
from openbooktranslation.server.security import PDF_CSP

from .conftest import Api, wait_until_idle


async def test_build_then_download_an_epub(api: Api, tmp_path: Path) -> None:
    project = await api.import_epub(tmp_path)
    await api.client.post(f"/api/projects/{project.slug}/jobs")
    await wait_until_idle(api, project)
    await api.client.patch(
        f"/api/projects/{project.slug}/blocks/0000-00000", json={"text": "Editado"}
    )

    built = await api.client.post(f"/api/projects/{project.slug}/exports")

    assert built.status_code == 201
    report = built.json()
    name = "Three Fables of Aesop - Aesop.epub"
    assert report["name"] == name
    assert report["format"] == "epub"
    assert (report["total"], report["translated"], report["untranslated"]) == (25, 25, 0)
    assert report["edited"] == 1
    assert report["invalid"] == []
    assert report["url"] == f"/api/projects/{project.slug}/exports/{quote(name)}"
    assert report["size"] > 0

    inline = await api.client.get(report["url"])
    attachment = await api.client.get(report["url"], params={"download": 1})

    assert inline.status_code == 200
    assert inline.headers["content-type"] == "application/epub+zip"
    assert inline.headers["content-disposition"].startswith("inline")
    assert attachment.headers["content-disposition"].startswith("attachment")
    with zipfile.ZipFile(BytesIO(inline.content)) as archive:
        assert archive.read("mimetype") == b"application/epub+zip"
        texts = [archive.read(n).decode() for n in archive.namelist() if n.endswith(".xhtml")]
    assert any("[xx] " in text for text in texts)


async def test_exports_are_listed(api: Api, tmp_path: Path) -> None:
    project = await api.import_md(tmp_path)
    assert (await api.client.get(f"/api/projects/{project.slug}/exports")).json() == []

    await api.client.post(f"/api/projects/{project.slug}/exports", json={"format": "md"})
    (project.paths.output_dir / ".partial.md.tmp").write_text("x", encoding="utf-8")

    listed = (await api.client.get(f"/api/projects/{project.slug}/exports")).json()

    assert [item["name"] for item in listed] == ["One.md"]
    download = await api.client.get(listed[0]["url"])
    assert download.headers["content-type"] == "text/markdown; charset=utf-8"
    assert "Alpha" in download.text  # nothing translated yet: the source text is kept


async def test_an_invalid_format_is_a_400(api: Api, tmp_path: Path) -> None:
    project = await api.import_md(tmp_path)

    response = await api.client.post(
        f"/api/projects/{project.slug}/exports", json={"format": "epub"}
    )

    assert response.status_code == 400
    assert response.json()["error"]["code"] == "export_error"


@pytest.mark.parametrize(
    "name",
    [
        "..%2Fpipeline.yaml",
        "..%2F..%2Fsettings.yaml",
        "%2E%2E",
        ".hidden.epub",
        "project.sqlite",
        "nope.epub",
        "a%5C..%5Cpipeline.yaml",
    ],
)
async def test_path_traversal_in_the_name_is_a_404(api: Api, tmp_path: Path, name: str) -> None:
    project = await api.import_md(tmp_path)
    await api.client.post(f"/api/projects/{project.slug}/exports")
    (project.paths.output_dir / ".hidden.epub").write_text("secret", encoding="utf-8")

    response = await api.client.get(f"/api/projects/{project.slug}/exports/{name}")

    assert response.status_code == 404
    assert "secret" not in response.text
    assert "version" not in response.text


@pytest.mark.parametrize(
    ("on_disk", "requested"),
    [
        ("‮evil.md", "%E2%80%AEevil.md"),  # right-to-left override
        (" One.md", "%20One.md"),  # leading space
        ("One .md", "One%20.md"),  # space before the extension
        (None, quote("é" * 150 + ".md")),  # 305 bytes: no file system allows it
    ],
)
async def test_unsafe_names_are_neither_listed_nor_served(
    api: Api, tmp_path: Path, on_disk: str | None, requested: str
) -> None:
    project = await api.import_md(tmp_path)
    await api.client.post(f"/api/projects/{project.slug}/exports")
    if on_disk is not None:
        (project.paths.output_dir / on_disk).write_text("sneaky", encoding="utf-8")

    listed = (await api.client.get(f"/api/projects/{project.slug}/exports")).json()
    response = await api.client.get(f"/api/projects/{project.slug}/exports/{requested}")

    assert [item["name"] for item in listed] == ["One.md"]
    assert response.status_code == 404
    assert "sneaky" not in response.text


async def test_a_translated_title_names_the_export_and_its_download(
    api: Api, tmp_path: Path
) -> None:
    project = await api.import_epub(tmp_path)
    await project.repo.save_book_metadata(
        "pt-BR", "Três Fábulas: Edição", ["Esopo"], origin="user", mode="replace"
    )

    built = (await api.client.post(f"/api/projects/{project.slug}/exports")).json()

    name = "Três Fábulas - Edição - Esopo.epub"
    assert built["name"] == name
    assert built["url"] == f"/api/projects/{project.slug}/exports/{quote(name)}"
    listed = (await api.client.get(f"/api/projects/{project.slug}/exports")).json()
    assert [item["name"] for item in listed] == [name]
    download = await api.client.get(listed[0]["url"], params={"download": 1})
    assert download.status_code == 200
    disposition = download.headers["content-disposition"]
    assert disposition.startswith("attachment")
    assert f"filename*=utf-8''{quote(name)}" in disposition
    with zipfile.ZipFile(BytesIO(download.content)) as archive:
        opf = archive.read("OEBPS/content.opf").decode()
    assert "Três Fábulas: Edição" in opf  # the title inside keeps its colon


async def test_build_list_and_download_a_pdf(api: Api, tmp_path: Path) -> None:
    project = await api.import_epub(tmp_path)
    await api.client.post(f"/api/projects/{project.slug}/jobs")
    await wait_until_idle(api, project)
    base = f"/api/projects/{project.slug}"
    await api.client.put(f"{base}/cover", files={"file": ("cover.png", png(), "image/png")})

    built = await api.client.post(f"{base}/exports", json={"format": "pdf"})

    assert built.status_code == 201, built.text
    report = built.json()
    name = "Three Fables of Aesop - Aesop.pdf"
    assert (report["name"], report["format"]) == (name, "pdf")
    assert (report["total"], report["translated"], report["untranslated"]) == (25, 25, 0)
    assert report["pages"] is None
    assert report["cover"] == "custom"
    assert report["url"] == f"{base}/exports/{quote(name)}"
    listed = (await api.client.get(f"{base}/exports")).json()
    assert [item["name"] for item in listed] == [name]

    inline = await api.client.get(report["url"])
    attachment = await api.client.get(report["url"], params={"download": 1})

    assert inline.status_code == 200
    assert inline.headers["content-type"] == "application/pdf"
    assert inline.headers["content-disposition"].startswith("inline")
    assert attachment.headers["content-disposition"].startswith("attachment")
    assert inline.content.startswith(b"%PDF-")
    reader = pypdf.PdfReader(BytesIO(inline.content))
    assert "[xx]" in " ".join(page.extract_text() for page in reader.pages)
    # browsers show it in their own viewer: no app CSP that could break it, still not framable
    assert inline.headers["content-security-policy"] == PDF_CSP
    assert inline.headers["x-frame-options"] == "SAMEORIGIN"
    assert inline.headers["x-content-type-options"] == "nosniff"


async def test_a_pdf_render_failure_is_a_500_and_leaves_nothing_behind(
    api: Api, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    project = await api.import_md(tmp_path)

    def broken(_epub: Path, out: Path, **_kwargs: object) -> None:
        out.write_bytes(b"%PDF-half")
        raise PdfRenderError("Typst could not render the PDF: boom")

    monkeypatch.setattr(rebuild, "render_pdf", broken)

    response = await api.client.post(
        f"/api/projects/{project.slug}/exports", json={"format": "pdf"}
    )

    assert response.status_code == 500
    assert response.json()["error"] == {
        "code": "pdf_failed",
        "message": "Typst could not render the PDF: boom",
    }
    assert list(project.paths.output_dir.iterdir()) == []
    assert (await api.client.get(f"/api/projects/{project.slug}/exports")).json() == []


async def test_pdf_is_a_valid_format_for_a_markdown_book(api: Api, tmp_path: Path) -> None:
    project = await api.import_md(tmp_path)

    built = await api.client.post(f"/api/projects/{project.slug}/exports", json={"format": "pdf"})

    assert built.status_code == 201
    assert (built.json()["name"], built.json()["cover"]) == ("One.pdf", "none")


async def test_a_symlink_out_of_the_output_folder_is_not_served(api: Api, tmp_path: Path) -> None:
    project = await api.import_md(tmp_path)
    project.paths.output_dir.mkdir(exist_ok=True)
    try:
        (project.paths.output_dir / "link.md").symlink_to(project.paths.pipeline)
    except OSError:  # pragma: no cover - Windows without Developer Mode or admin rights
        pytest.skip("this account cannot create symbolic links")

    response = await api.client.get(f"/api/projects/{project.slug}/exports/link.md")

    assert response.status_code == 404


# ---------------------------------------------------------------- cover (E11)


def png(size: tuple[int, int] = (400, 640), mode: str = "RGB") -> bytes:
    out = BytesIO()
    Image.new(mode, size, (10, 20, 30)).save(out, format="PNG")
    return out.getvalue()


async def test_epub_exports_report_the_e_reader_optimization(api: Api, tmp_path: Path) -> None:
    project = await api.import_epub(tmp_path)

    report = (await api.client.post(f"/api/projects/{project.slug}/exports")).json()

    assert report["pages"] == 4
    assert report["cover"] == "found"
    assert "SVG" in report["warnings"][0]


async def test_a_cover_is_uploaded_shown_used_and_removed(api: Api, tmp_path: Path) -> None:
    project = await api.import_epub(tmp_path)
    base = f"/api/projects/{project.slug}"
    assert (await api.client.get(base)).json()["cover_url"] is None
    assert (await api.client.get(f"{base}/cover")).status_code == 404

    uploaded = await api.client.put(
        f"{base}/cover", files={"file": ("cover.png", png(), "image/png")}
    )

    assert uploaded.status_code == 200
    cover = uploaded.json()
    assert (cover["media_type"], cover["width"], cover["height"]) == ("image/png", 400, 640)
    assert cover["url"].startswith(f"{base}/cover?v=")
    assert (await api.client.get(base)).json()["cover_url"] == cover["url"]
    image = await api.client.get(cover["url"])
    assert image.status_code == 200
    assert image.headers["content-type"] == "image/png"
    assert image.content == png()
    report = (await api.client.post(f"{base}/exports")).json()
    assert report["cover"] == "custom"
    assert report["warnings"] == []

    removed = await api.client.delete(f"{base}/cover")

    assert removed.status_code == 204
    assert (await api.client.get(base)).json()["cover_url"] is None
    assert (await api.client.delete(f"{base}/cover")).status_code == 204
    assert (await api.client.post(f"{base}/exports")).json()["cover"] == "found"


async def test_an_uploaded_cover_is_normalized(api: Api, tmp_path: Path) -> None:
    project = await api.import_epub(tmp_path)

    uploaded = await api.client.put(
        f"/api/projects/{project.slug}/cover",
        files={"file": ("cover.png", png((3200, 5120), "RGBA"), "image/png")},
    )

    cover = uploaded.json()
    assert (cover["media_type"], cover["width"], cover["height"]) == ("image/jpeg", 1600, 2560)
    image = await api.client.get(cover["url"])
    assert image.headers["content-type"] == "image/jpeg"


async def test_an_unusable_cover_is_a_415(api: Api, tmp_path: Path) -> None:
    project = await api.import_epub(tmp_path)

    response = await api.client.put(
        f"/api/projects/{project.slug}/cover",
        files={"file": ("cover.jpg", b"<svg/>", "image/jpeg")},
    )

    assert response.status_code == 415
    assert response.json()["error"]["code"] == "unsupported_media_type"
    assert project.paths.cover is None


async def test_a_too_large_cover_is_a_413(
    api: Api, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("openbooktranslation.server.routers.exports.MAX_COVER_BYTES", 100)
    project = await api.import_epub(tmp_path)

    response = await api.client.put(
        f"/api/projects/{project.slug}/cover",
        files={"file": ("cover.png", png(), "image/png")},
    )

    assert response.status_code == 413
    assert response.json()["error"]["code"] == "too_large"
