"""A project's pipeline configuration and glossary."""

from __future__ import annotations

from fastapi import APIRouter

from openbooktranslation.pipeline.config import PipelineConfig, valid_output_formats
from openbooktranslation.server.errors import ERROR_RESPONSES, ApiError, FieldError
from openbooktranslation.server.schemas import GlossaryDoc
from openbooktranslation.server.state import ProjectDep

router = APIRouter(tags=["configuration"], responses=ERROR_RESPONSES)


@router.get("/projects/{slug}/pipeline")
async def get_pipeline(project: ProjectDep) -> PipelineConfig:
    """The project's ``pipeline.yaml``."""
    return project.load_pipeline()


@router.put("/projects/{slug}/pipeline")
async def put_pipeline(project: ProjectDep, config: PipelineConfig) -> PipelineConfig:
    """Replace ``pipeline.yaml``. Invalid fields give a 422 with their paths in ``fields``.

    A running job keeps the configuration it started with; a resumed job uses the new one.
    """
    info = await project.repo.project_info()
    valid = valid_output_formats(info.source_format)
    if config.output.format not in valid:
        message = (
            f"cannot write a {info.source_format} book as {config.output.format};"
            f" valid: {', '.join(valid)}"
        )
        field = FieldError(path="output.format", message=message, type="value_error")
        raise ApiError(422, "validation_error", message, fields=[field])
    await project.save_pipeline(config)
    return project.load_pipeline()


@router.get("/projects/{slug}/glossary")
async def get_glossary(project: ProjectDep) -> GlossaryDoc:
    """The project's glossary."""
    return GlossaryDoc(entries=project.load_glossary())


@router.put("/projects/{slug}/glossary")
async def put_glossary(project: ProjectDep, glossary: GlossaryDoc) -> GlossaryDoc:
    """Replace the glossary. Terms must be unique (case-insensitive)."""
    seen: dict[str, int] = {}
    for index, entry in enumerate(glossary.entries):
        key = entry.term.casefold()
        if key in seen:
            message = f"duplicate term {entry.term!r} (also entry {seen[key]})"
            field = FieldError(path=f"entries.{index}.term", message=message, type="value_error")
            raise ApiError(422, "validation_error", message, fields=[field])
        seen[key] = index
    project.save_glossary(glossary.entries)
    return GlossaryDoc(entries=project.load_glossary())
