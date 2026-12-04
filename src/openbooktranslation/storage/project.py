"""Create (import), open, list and delete projects.

Import is transactional at the folder level: everything is built in a hidden staging folder
(``<data_dir>/projects/.staging-*``) and renamed to ``<data_dir>/projects/<slug>`` only when it
is complete. On any failure the staging folder is removed, so no partial project remains.
"""

from __future__ import annotations

import asyncio
import logging
import os
import shutil
import sqlite3
import tempfile
from collections.abc import Iterator, Sequence
from contextlib import closing
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from pydantic import BaseModel, ConfigDict

from openbooktranslation.formats.base import FormatOptions, detect_format, get_format, read_book
from openbooktranslation.pipeline.config import (
    AUTO_LANGUAGE,
    PipelineConfig,
    load_config,
    load_preset,
    save_config,
)
from openbooktranslation.pipeline.glossary import GlossaryEntry, load_glossary, save_glossary
from openbooktranslation.storage.db import MigrationError, connect, open_db
from openbooktranslation.storage.errors import ProjectNotFoundError, StorageError
from openbooktranslation.storage.paths import (
    DB_FILENAME,
    GLOSSARY_FILENAME,
    OUTPUT_DIRNAME,
    PIPELINE_FILENAME,
    SOURCE_STEM,
    ProjectPaths,
    is_valid_slug,
    projects_dir,
    slug_candidates,
)
from openbooktranslation.storage.repository import (
    ProjectInfo,
    Repository,
    StatusCounts,
    populate_project,
)

logger = logging.getLogger(__name__)

DEFAULT_PRESET = "fast"


class ProjectSummary(BaseModel):
    """A project as shown in the library: its metadata and overall progress."""

    model_config = ConfigDict(frozen=True)

    info: ProjectInfo
    progress: StatusCounts


@dataclass(frozen=True)
class Project:
    """An open project: its files and its database."""

    paths: ProjectPaths
    repo: Repository

    @property
    def slug(self) -> str:
        return self.paths.slug

    def load_pipeline(self) -> PipelineConfig:
        return load_config(self.paths.pipeline)

    async def save_pipeline(self, config: PipelineConfig) -> None:
        """Write ``pipeline.yaml`` and keep the languages in the project row in sync.

        A ``source_language`` of ``auto`` keeps the language recorded so far.
        """
        save_config(self.paths.pipeline, config)
        source = config.source_language
        if source == AUTO_LANGUAGE:
            source = (await self.repo.project_info()).source_language
        await self.repo.set_languages(source, config.target_language)

    def load_glossary(self) -> list[GlossaryEntry]:
        return load_glossary(self.paths.glossary)

    def save_glossary(self, entries: Sequence[GlossaryEntry]) -> None:
        save_glossary(self.paths.glossary, entries)


class ProjectStore:
    """All projects under ``<data_dir>/projects``."""

    def __init__(self, data_dir: Path) -> None:
        self.data_dir = data_dir

    @property
    def projects_dir(self) -> Path:
        return projects_dir(self.data_dir)

    def paths(self, slug: str) -> ProjectPaths:
        """The paths of project ``slug`` (raises ``InvalidSlugError`` for a bad slug)."""
        return ProjectPaths(self.data_dir, slug)

    # ------------------------------------------------------------ create

    async def create_project(
        self,
        file: Path,
        target_language: str,
        preset: str = DEFAULT_PRESET,
        *,
        title: str | None = None,
        source_language: str | None = None,
        format_options: FormatOptions | None = None,
    ) -> Project:
        """Import ``file`` as a new project.

        Copies the source, reads and segments it, stores its documents and blocks with every
        translation ``pending``, and writes ``pipeline.yaml`` (from ``preset``, with the
        languages filled in) and an empty ``glossary.yaml``. ``title`` overrides the book's
        title (it also decides the slug). On failure nothing is left behind.
        """
        paths = await asyncio.to_thread(
            self._create,
            Path(file),
            target_language,
            preset,
            title,
            source_language,
            format_options or FormatOptions(),
        )
        return Project(paths, Repository(paths.db))

    def _create(
        self,
        file: Path,
        target_language: str,
        preset: str,
        title: str | None,
        source_language: str | None,
        options: FormatOptions,
    ) -> ProjectPaths:
        # Validate the cheap things before touching the disk.
        config = load_preset(
            preset,
            target_language=target_language,
            source_language=source_language or AUTO_LANGUAGE,
        )
        if not file.is_file():
            raise FileNotFoundError(f"no such book file: {file}")
        format_id = detect_format(file)
        suffix = get_format(format_id).extensions[0]

        root = self.projects_dir
        root.mkdir(parents=True, exist_ok=True)
        staging = Path(tempfile.mkdtemp(prefix=".staging-", dir=root))
        try:
            source = staging / f"{SOURCE_STEM}{suffix}"
            shutil.copyfile(file, source)
            book = read_book(source, options, format_id=format_id)
            display_title = (title or book.title).strip() or file.stem

            save_config(staging / PIPELINE_FILENAME, config)
            save_glossary(staging / GLOSSARY_FILENAME, [])
            (staging / OUTPUT_DIRNAME).mkdir()

            candidates = self._free_slugs(display_title)
            slug = next(candidates)
            with closing(open_db(staging / DB_FILENAME)) as conn:
                populate_project(
                    conn,
                    slug=slug,
                    title=display_title,
                    book=book,
                    source_file=source.name,
                    original_filename=file.name,
                    source_language=source_language or book.language,
                    target_language=target_language,
                    format_options=options,
                    now=datetime.now(UTC),
                )
            slug = self._publish(staging, slug, candidates)
        except BaseException:
            shutil.rmtree(staging, ignore_errors=True)
            raise
        logger.info(
            "imported %s as project %s (%d documents, %d blocks)",
            file.name,
            slug,
            len(book.documents),
            len(book.iter_blocks()),
        )
        return self.paths(slug)

    def _free_slugs(self, title: str) -> Iterator[str]:
        return (slug for slug in slug_candidates(title) if not (self.projects_dir / slug).exists())

    def _publish(self, staging: Path, slug: str, candidates: Iterator[str]) -> str:
        """Rename the staging folder to its final name, taking the next free slug if another
        import claimed ``slug`` in the meantime."""
        while True:
            target = self.projects_dir / slug
            try:
                staging.rename(target)
            except OSError:
                if not target.exists():
                    raise
                slug = next(candidates)
                with closing(connect(staging / DB_FILENAME)) as conn:
                    conn.execute("UPDATE project SET slug = ? WHERE id = 1", (slug,))
                continue
            return slug

    # ------------------------------------------------------------ open / list / delete

    async def open_project(self, slug: str) -> Project:
        """Open an existing project, applying pending schema migrations."""
        paths = self.paths(slug)
        if not paths.db.is_file():
            raise ProjectNotFoundError(slug)
        await asyncio.to_thread(lambda: open_db(paths.db).close())
        return Project(paths, Repository(paths.db))

    async def list_projects(self) -> list[ProjectSummary]:
        """Every project with its progress, most recently updated first.

        Folders that are not projects are ignored; unreadable projects are logged and skipped.
        """
        root = self.projects_dir
        if not root.is_dir():
            return []
        summaries: list[ProjectSummary] = []
        for entry in sorted(root.iterdir()):
            if not (is_valid_slug(entry.name) and (entry / DB_FILENAME).is_file()):
                continue
            try:
                project = await self.open_project(entry.name)
                info = await project.repo.project_info()
                progress = await project.repo.progress()
            except (sqlite3.Error, MigrationError, StorageError, ValueError) as exc:
                logger.warning("skipping unreadable project %s: %s", entry.name, exc)
                continue
            summaries.append(ProjectSummary(info=info, progress=progress.overall))
        summaries.sort(key=lambda s: s.info.updated_at, reverse=True)
        return summaries

    async def delete_project(self, slug: str) -> None:
        """Delete a project folder and everything in it."""
        paths = self.paths(slug)
        if not paths.root.is_dir():
            raise ProjectNotFoundError(slug)

        def remove() -> None:
            # Move it out of sight first, so a half-deleted project never shows up as a project.
            trash = Path(tempfile.mkdtemp(prefix=".trash-", dir=self.projects_dir))
            moved = trash / slug
            os.replace(paths.root, moved)
            shutil.rmtree(trash)

        await asyncio.to_thread(remove)
        logger.info("deleted project %s", slug)
