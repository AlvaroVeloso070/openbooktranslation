"""Exports: build, list, download (inline or attachment), name sanitizing."""

from __future__ import annotations

import zipfile
from io import BytesIO
from pathlib import Path

import pytest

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
    name = f"{project.slug}.pt-BR.epub"
    assert report["name"] == name
    assert report["format"] == "epub"
    assert (report["total"], report["translated"], report["untranslated"]) == (25, 25, 0)
    assert report["edited"] == 1
    assert report["invalid"] == []
    assert report["url"] == f"/api/projects/{project.slug}/exports/{name}"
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

    assert [item["name"] for item in listed] == [f"{project.slug}.pt-BR.md"]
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


async def test_a_symlink_out_of_the_output_folder_is_not_served(api: Api, tmp_path: Path) -> None:
    project = await api.import_md(tmp_path)
    project.paths.output_dir.mkdir(exist_ok=True)
    (project.paths.output_dir / "link.md").symlink_to(project.paths.pipeline)

    response = await api.client.get(f"/api/projects/{project.slug}/exports/link.md")

    assert response.status_code == 404
