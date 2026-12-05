"""The title and authors per target language (E16): ``book_metadata`` in the repository."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from openbooktranslation.storage.project import Project
from openbooktranslation.storage.repository import MetadataSaveMode, Repository

T0 = datetime(2026, 12, 5, 10, 0, tzinfo=UTC)


class Clock:
    def __init__(self) -> None:
        self.now = T0

    def __call__(self) -> datetime:
        return self.now

    def tick(self) -> datetime:
        self.now += timedelta(minutes=1)
        return self.now


@pytest.fixture
def clock() -> Clock:
    return Clock()


@pytest.fixture
def repo(project: Project, clock: Clock) -> Repository:
    return Repository(project.paths.db, clock=clock)


async def test_nothing_is_stored_at_first(repo: Repository) -> None:
    assert await repo.book_metadata("pt-BR") is None
    assert await repo.delete_book_metadata("pt-BR") is False


async def test_a_row_is_stored_per_language(repo: Repository) -> None:
    pt = await repo.save_book_metadata(
        "pt-BR",
        "Três Fábulas",
        ["Esopo"],
        origin="engine",
        engine="fake",
        model="m",
        mode="insert",
    )
    de = await repo.save_book_metadata("de", "Drei Fabeln", [], origin="user", mode="insert")

    assert pt is not None
    assert de is not None
    assert (pt.language, pt.title, pt.authors, pt.origin) == (
        "pt-BR",
        "Três Fábulas",
        ["Esopo"],
        "engine",
    )
    assert (pt.engine, pt.model, pt.updated_at) == ("fake", "m", T0)
    assert (de.engine, de.model, de.authors) == (None, None, [])
    assert await repo.book_metadata("pt-BR") == pt
    assert await repo.book_metadata("de") == de
    assert await repo.book_metadata("fr") is None


async def test_saving_touches_the_project(repo: Repository, clock: Clock) -> None:
    stamp = clock.tick()

    await repo.save_book_metadata("pt-BR", "T", ["A"], origin="user", mode="replace")

    assert (await repo.project_info()).updated_at == stamp
    later = clock.tick()
    assert await repo.delete_book_metadata("pt-BR") is True
    assert (await repo.project_info()).updated_at == later


async def test_insert_never_replaces_a_row(repo: Repository, clock: Clock) -> None:
    first = await repo.save_book_metadata("pt-BR", "Primeiro", [], origin="engine", mode="insert")
    before = (await repo.project_info()).updated_at
    clock.tick()

    again = await repo.save_book_metadata("pt-BR", "Segundo", [], origin="engine", mode="insert")

    assert again is None
    assert await repo.book_metadata("pt-BR") == first
    assert (await repo.project_info()).updated_at == before  # nothing written


@pytest.mark.parametrize(
    ("stored", "mode", "replaced"),
    [
        ("engine", "keep_edit", True),
        ("user", "keep_edit", False),
        ("engine", "replace", True),
        ("user", "replace", True),
    ],
)
async def test_keep_edit_replaces_suggestions_but_not_edits(
    repo: Repository, clock: Clock, stored: str, mode: MetadataSaveMode, replaced: bool
) -> None:
    origin = "user" if stored == "user" else "engine"
    old = await repo.save_book_metadata("pt-BR", "Velho", ["A"], origin=origin, mode="insert")
    clock.tick()

    new = await repo.save_book_metadata(
        "pt-BR", "Novo", ["B", "C"], origin="engine", engine="fake", mode=mode
    )

    current = await repo.book_metadata("pt-BR")
    if replaced:
        assert new == current
        assert current is not None
        assert (current.title, current.authors, current.origin) == ("Novo", ["B", "C"], "engine")
        assert current.updated_at == clock.now
    else:
        assert new is None
        assert current == old


async def test_delete_forgets_one_language(repo: Repository) -> None:
    await repo.save_book_metadata("pt-BR", "T", [], origin="user", mode="insert")
    await repo.save_book_metadata("de", "D", [], origin="user", mode="insert")

    assert await repo.delete_book_metadata("pt-BR") is True

    assert await repo.book_metadata("pt-BR") is None
    assert await repo.book_metadata("de") is not None
