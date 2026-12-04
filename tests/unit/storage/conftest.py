"""Fixtures for storage tests: a small project imported from a Markdown file."""

from __future__ import annotations

from pathlib import Path

import pytest

from openbooktranslation.storage.project import Project, ProjectStore
from openbooktranslation.storage.repository import Repository

# Two documents (split at level-1 headings), three blocks each:
#   0000-00000 heading "One", 0000-00001 "Alpha.", 0000-00002 "Beta ⟦1⟧bold⟦/1⟧."
#   0001-00000 heading "Two", 0001-00001 "Gamma.", 0001-00002 "Delta."
SAMPLE_MD = "# One\n\nAlpha.\n\nBeta *bold*.\n\n# Two\n\nGamma.\n\nDelta.\n"
SAMPLE_IDS = (
    "0000-00000",
    "0000-00001",
    "0000-00002",
    "0001-00000",
    "0001-00001",
    "0001-00002",
)


def write_sample(directory: Path, name: str = "sample.md", text: str = SAMPLE_MD) -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / name
    path.write_text(text, encoding="utf-8")
    return path


@pytest.fixture
def store(data_dir: Path) -> ProjectStore:
    return ProjectStore(data_dir)


@pytest.fixture
async def project(store: ProjectStore, tmp_path: Path) -> Project:
    return await store.create_project(write_sample(tmp_path / "in"), "pt-BR")


@pytest.fixture
def repo(project: Project) -> Repository:
    return project.repo
