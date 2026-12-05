"""The book's title and authors in the target language (E16).

They name the exported files (``"<title> - <authors>.epub"``) and replace the original title
and authors inside them (EPUB, DOCX). They are stored per target language in the project
database (``book_metadata``):

- at the start of a job, when the target language has no row yet, :func:`suggest_metadata`
  asks the engine once (``engine.complete_json`` → :class:`BookMetadataResult`) and stores the
  answer as an ``engine`` row;
- the user can edit them (a ``user`` row), which the engine never replaces unless asked to
  (``replace_edit``), or go back to the original;
- without a row, :func:`export_metadata` gives the original title and authors.

An empty suggestion (no title) is not stored. When the engine returns another number of
authors than the book has, the original names are kept. Engine errors propagate; a job
reports them and goes on (see :mod:`openbooktranslation.pipeline.jobs`).
"""

from __future__ import annotations

import json
import logging
import unicodedata
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field

from openbooktranslation.engines.base import Engine
from openbooktranslation.pipeline.config import PipelineConfig
from openbooktranslation.pipeline.prompts import filter_glossary, render_metadata_system
from openbooktranslation.storage.project import Project
from openbooktranslation.storage.repository import (
    BookMetadataRecord,
    MetadataOrigin,
    MetadataSaveMode,
)

logger = logging.getLogger(__name__)

MAX_TITLE_CHARS = 500
MAX_AUTHORS = 20
MAX_AUTHOR_CHARS = 300
MAX_HEADINGS = 20
"""At most this many chapter titles go into the request, for context."""


class BookMetadataResult(BaseModel):
    """The JSON the engine must answer with. Both fields have defaults: an engine without an
    answer (the fake engine) means "no suggestion"."""

    model_config = ConfigDict(str_strip_whitespace=True)

    title: str = Field(default="", max_length=MAX_TITLE_CHARS)
    authors: list[str] = Field(default_factory=list[str], max_length=MAX_AUTHORS)


class MetadataEditedError(Exception):
    """Suggesting a title would replace the user's edit, and that was not asked for."""

    def __init__(self, language: str) -> None:
        super().__init__(
            f"the title and authors in {language} were edited by you; ask again with"
            " replace_edit to replace them with a suggestion"
        )
        self.language = language


@dataclass(frozen=True)
class ExportMetadata:
    """The title and authors an export uses (inside the file and in its name)."""

    title: str
    authors: tuple[str, ...]
    translated: bool
    """A stored row for the target language (``False``: the original title and authors)."""
    origin: MetadataOrigin | None = None
    updated_at: datetime | None = None


@dataclass(frozen=True)
class MetadataOutcome:
    """What :func:`suggest_metadata` did."""

    record: BookMetadataRecord | None
    """The stored row; ``None`` when nothing was stored (empty suggestion, or a row that the
    save mode keeps)."""
    suggested: BookMetadataResult = field(default_factory=BookMetadataResult)
    """The engine's answer, normalized."""


def _plain(text: str) -> str:
    return " ".join(unicodedata.normalize("NFC", text).split())


def normalize_metadata(title: str, authors: Iterable[str]) -> tuple[str, list[str]]:
    """The title and authors with whitespace collapsed (NFC); empty names are dropped."""
    return _plain(title), [name for name in (_plain(author) for author in authors) if name]


async def export_metadata(project: Project, language: str) -> ExportMetadata:
    """The stored title and authors for ``language``, else the original ones."""
    record = await project.repo.book_metadata(language)
    if record is not None:
        return ExportMetadata(
            title=record.title,
            authors=tuple(record.authors),
            translated=True,
            origin=record.origin,
            updated_at=record.updated_at,
        )
    info = await project.repo.project_info()
    return ExportMetadata(title=info.title, authors=tuple(info.authors), translated=False)


def render_metadata_user(
    *,
    title: str,
    authors: Sequence[str],
    book_language: str | None,
    headings: Sequence[str],
) -> str:
    """The user message: the original title and authors, and some chapter titles."""
    payload = {
        "title": title,
        "authors": list(authors),
        "book_language": book_language,
        "headings": list(headings[:MAX_HEADINGS]),
    }
    return json.dumps(payload, ensure_ascii=False, indent=1)


async def suggest_metadata(
    project: Project,
    engine: Engine,
    config: PipelineConfig,
    *,
    mode: MetadataSaveMode,
) -> MetadataOutcome:
    """Ask ``engine`` for the title and authors in ``config.target_language`` and store them
    as an ``engine`` row with ``mode`` (see :meth:`Repository.save_book_metadata`)."""
    repo = project.repo
    info = await repo.project_info()
    headings = [doc.title for doc in await repo.documents() if doc.title]
    glossary = filter_glossary(project.load_glossary(), [info.title, *info.authors])
    system = render_metadata_system(
        source_language=config.source_language,
        target_language=config.target_language,
        style_prompt=config.stages.translate.style_prompt,
        glossary=glossary,
    )
    user = render_metadata_user(
        title=info.title,
        authors=info.authors,
        book_language=info.book_language,
        headings=headings,
    )
    result = await engine.complete_json(
        system, user, BookMetadataResult, model=config.engine.model, effort="low"
    )
    title, authors = normalize_metadata(result.title, result.authors)
    suggested = BookMetadataResult(title=title, authors=authors)
    if not title:
        logger.info("no title suggested for %s in %s", project.slug, config.target_language)
        return MetadataOutcome(record=None, suggested=suggested)
    if info.authors and len(authors) != len(info.authors):
        logger.warning(
            "the engine gave %d author(s) for the %d of %s; keeping the original names",
            len(authors),
            len(info.authors),
            project.slug,
        )
        authors = list(info.authors)
    record = await repo.save_book_metadata(
        config.target_language,
        title,
        authors,
        origin="engine",
        engine=config.engine.id,
        model=config.engine.model,
        mode=mode,
    )
    return MetadataOutcome(record=record, suggested=suggested)


__all__ = [
    "BookMetadataResult",
    "ExportMetadata",
    "MetadataEditedError",
    "MetadataOutcome",
    "export_metadata",
    "normalize_metadata",
    "render_metadata_user",
    "suggest_metadata",
]
