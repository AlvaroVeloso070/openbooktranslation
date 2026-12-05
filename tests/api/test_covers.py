"""Covers and chapters in the library (E12-4)."""

from __future__ import annotations

import io
from pathlib import Path

from PIL import Image

from openbooktranslation.storage.project import Project
from tests.helpers.books import build_epub, fables_with_cover

from .conftest import Api, use_fake_engine


def png(color: tuple[int, int, int] = (10, 20, 30)) -> bytes:
    out = io.BytesIO()
    Image.new("RGB", (400, 640), color).save(out, format="PNG")
    return out.getvalue()


BOOK_COVER = png()


async def import_fables_with_cover(api: Api, tmp_path: Path) -> Project:
    epub = build_epub(
        "public-domain-short", tmp_path / "in" / "fables.epub", fables_with_cover(BOOK_COVER)
    )
    project = await api.store.create_project(epub, "pt-BR")
    use_fake_engine(project)
    return project


async def test_the_book_cover_is_in_the_library_and_served(api: Api, tmp_path: Path) -> None:
    project = await import_fables_with_cover(api, tmp_path)
    base = f"/api/projects/{project.slug}"

    listed = (await api.client.get("/api/projects")).json()[0]
    details = (await api.client.get(base)).json()

    assert listed["cover_url"] == details["cover_url"]
    assert listed["cover_url"].startswith(f"{base}/cover?v=")
    assert (listed["cover"], details["cover"]) == ("found", "found")
    assert listed["chapters"] == details["chapters"] == 4  # title + 3 fables (nav: non-linear)
    image = await api.client.get(listed["cover_url"])
    assert image.status_code == 200
    assert image.headers["content-type"] == "image/png"
    assert image.headers["cache-control"] == "no-cache"
    assert image.headers["etag"] == f'"{listed["cover_url"].split("?v=")[1]}"'
    assert image.content == BOOK_COVER
    assert (project.paths.cache_dir / "book-cover.png").is_file()


async def test_a_chosen_cover_wins_until_it_is_removed(api: Api, tmp_path: Path) -> None:
    project = await import_fables_with_cover(api, tmp_path)
    base = f"/api/projects/{project.slug}"
    found = (await api.client.get(base)).json()["cover_url"]
    chosen = png((200, 0, 0))

    uploaded = await api.client.put(
        f"{base}/cover", files={"file": ("mine.png", chosen, "image/png")}
    )

    details = (await api.client.get(base)).json()
    assert (details["cover"], details["cover_url"]) == ("custom", uploaded.json()["url"])
    assert details["cover_url"] != found
    assert (await api.client.get(f"{base}/cover")).content == chosen

    await api.client.delete(f"{base}/cover")
    after = (await api.client.get(base)).json()
    assert (after["cover"], after["cover_url"]) == ("found", found)
    assert (await api.client.get(f"{base}/cover")).content == BOOK_COVER


async def test_if_none_match_gives_a_304(api: Api, tmp_path: Path) -> None:
    project = await import_fables_with_cover(api, tmp_path)
    url = f"/api/projects/{project.slug}/cover"
    etag = (await api.client.get(url)).headers["etag"]

    same = await api.client.get(url, headers={"If-None-Match": etag})
    listed = await api.client.get(url, headers={"If-None-Match": f'"other", W/{etag}'})
    star = await api.client.get(url, headers={"If-None-Match": "*"})
    other = await api.client.get(url, headers={"If-None-Match": '"other"'})

    assert same.status_code == listed.status_code == star.status_code == 304
    assert same.content == b""
    assert same.headers["etag"] == etag
    assert other.status_code == 200


async def test_a_book_without_a_cover_has_none(api: Api, tmp_path: Path) -> None:
    project = await api.import_epub(tmp_path)  # its cover is SVG: not shown
    base = f"/api/projects/{project.slug}"

    details = (await api.client.get(base)).json()

    assert (details["cover_url"], details["cover"], details["chapters"]) == (None, None, 4)
    response = await api.client.get(f"{base}/cover")
    assert response.status_code == 404
    assert response.json()["error"]["code"] == "cover_not_found"


async def test_text_books_have_no_cover_unless_one_is_chosen(api: Api, tmp_path: Path) -> None:
    project = await api.import_md(tmp_path)
    base = f"/api/projects/{project.slug}"

    listed = (await api.client.get("/api/projects")).json()[0]
    assert (listed["cover_url"], listed["cover"], listed["chapters"]) == (None, None, 2)
    assert (await api.client.get(f"{base}/cover")).status_code == 404

    await api.client.put(f"{base}/cover", files={"file": ("c.png", png(), "image/png")})
    listed = (await api.client.get("/api/projects")).json()[0]
    assert listed["cover"] == "custom"
    assert (await api.client.get(listed["cover_url"])).status_code == 200
