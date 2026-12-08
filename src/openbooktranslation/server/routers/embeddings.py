"""Embedding providers (E17, ADR 0017): what this machine can use, and in-process model downloads.

- ``GET /embeddings``: whether the ``embed`` extra is installed, the in-process models and
  whether each is downloaded, and the models the user's Ollama has.
- ``POST/GET/DELETE /embeddings/models/download`` and ``.../events``: download an in-process
  model, with progress, like an Ollama model download (one at a time,
  :class:`~openbooktranslation.server.model_pull.PullManager`). Starting one needs the app's
  ``Origin``. An Ollama embedding model is downloaded with the Ollama routes
  (``/engines/ollama/models/pull``).
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator, Callable

from fastapi import APIRouter
from fastapi.responses import StreamingResponse

from openbooktranslation.embeddings import onnx
from openbooktranslation.embeddings.errors import EmbeddingModelError
from openbooktranslation.embeddings.ollama import DEFAULT_OLLAMA_MODEL, SUGGESTED_OLLAMA_MODELS
from openbooktranslation.engines.errors import EngineError, EngineUnavailable
from openbooktranslation.engines.ollama import PullProgress
from openbooktranslation.server.errors import ERROR_RESPONSES, ApiError, ErrorResponse
from openbooktranslation.server.model_pull import Puller, PullManager
from openbooktranslation.server.routers.engine_setup import (
    LastEventIdHeader,
    LastEventIdQuery,
    events_doc,
    ollama_engine,
    pull_out,
    stream_task,
)
from openbooktranslation.server.schemas import (
    EmbeddingDownloadIn,
    EmbeddingModelOut,
    EmbeddingsOut,
    ModelPullOut,
)
from openbooktranslation.server.security import AppOriginDep
from openbooktranslation.server.state import AppState, StateDep

router = APIRouter(
    tags=["embeddings"],
    responses={
        **ERROR_RESPONSES,
        403: {"model": ErrorResponse, "description": "Missing or foreign Origin"},
    },
)

DOWNLOADING = "downloading"


def _downloads(state: AppState) -> PullManager:
    if state.embedding_downloads is None:  # pragma: no cover - create_app always sets it
        raise ApiError(500, "internal_error", "model downloads are not set up")
    return state.embedding_downloads


async def _ollama_models(state: AppState) -> list[str] | None:
    if state.fake_setup is not None:
        return None
    try:
        return await ollama_engine(state).installed_models()
    except EngineUnavailable:
        return None


@router.get("/embeddings")
async def embeddings_status(state: StateDep) -> EmbeddingsOut:
    """What the embedding providers can do here: the extra, the in-process models, Ollama's."""
    root = onnx.models_dir()
    return EmbeddingsOut(
        extra_installed=onnx.embed_extra_available(),
        models_dir=str(root),
        onnx_models=[
            EmbeddingModelOut(
                name=spec.name,
                license=spec.license,
                size=spec.size,
                downloaded=onnx.is_downloaded(spec, root),
                default=spec.name == onnx.DEFAULT_ONNX_MODEL,
            )
            for spec in sorted(
                onnx.ONNX_MODELS.values(),
                key=lambda spec: (spec.name != onnx.DEFAULT_ONNX_MODEL, spec.name),
            )
        ],
        ollama_default=DEFAULT_OLLAMA_MODEL,
        ollama_suggested=list(SUGGESTED_OLLAMA_MODELS),
        ollama_models=await _ollama_models(state),
    )


@router.post("/embeddings/models/download", status_code=202, dependencies=[AppOriginDep])
async def download_embedding_model(body: EmbeddingDownloadIn, state: StateDep) -> ModelPullOut:
    """Download an in-process model (follow ``/download/events``). 404 ``unknown_model``;
    409 ``pull_running`` while another download runs."""
    if body.name not in onnx.ONNX_MODELS:
        raise ApiError(404, "unknown_model", f"no in-process embedding model {body.name!r}")
    downloads = _downloads(state)
    busy = downloads.current
    if busy is not None:
        raise ApiError(409, "pull_running", f"{busy.name} is already downloading")
    return pull_out(downloads.start(body.name))


@router.get("/embeddings/models/download")
async def get_embedding_download(state: StateDep) -> ModelPullOut:
    """The latest in-process model download in this server run (404 ``pull_not_found``)."""
    download = _downloads(state).latest
    if download is None:
        raise ApiError(404, "pull_not_found", "no model download in this session")
    return pull_out(download)


@router.get(
    "/embeddings/models/download/events",
    response_class=StreamingResponse,
    responses=events_doc(
        "Server-sent events of the latest in-process model download: `progress` events "
        "(PullProgressEvent, status `downloading`, bytes of both files), then one `finished` "
        "(PullFinishedEvent). `Last-Event-ID` resumes.",
        "PullProgressEvent",
        "PullFinishedEvent",
    ),
)
async def embedding_download_events(
    state: StateDep,
    last_event_id: LastEventIdHeader = None,
    last_event_id_query: LastEventIdQuery = None,
) -> StreamingResponse:
    """The progress of the latest in-process model download (``text/event-stream``)."""
    download = _downloads(state).latest
    if download is None:
        raise ApiError(404, "pull_not_found", "no model download in this session")
    return stream_task(state, download.log, download.id, last_event_id or last_event_id_query)


@router.delete("/embeddings/models/download", dependencies=[AppOriginDep])
async def cancel_embedding_download(state: StateDep) -> ModelPullOut:
    """Stop the running in-process model download (409 ``pull_not_running``)."""
    download = await _downloads(state).cancel()
    if download is None:
        raise ApiError(409, "pull_not_running", "no model download is running")
    return pull_out(download)


def onnx_puller(**download_options: object) -> Puller:
    """Download a registry model as a stream of :class:`PullProgress` (bytes of both files);
    download errors are raised as :class:`EngineError`, as the download manager expects."""

    async def pull(name: str) -> AsyncIterator[PullProgress]:
        spec = onnx.get_spec(name)
        progress: asyncio.Queue[tuple[int, int] | None] = asyncio.Queue()

        async def run() -> None:
            try:
                await onnx.download_model(
                    spec,
                    onnx.models_dir(),
                    progress=lambda done, total: progress.put_nowait((done, total)),
                    **download_options,  # pyright: ignore[reportArgumentType]
                )
            finally:
                progress.put_nowait(None)

        task = asyncio.create_task(run())
        try:
            yield PullProgress(status=DOWNLOADING, total=spec.size, completed=0)
            while (item := await progress.get()) is not None:
                yield PullProgress(status=DOWNLOADING, total=item[1], completed=item[0])
            await task
        except EmbeddingModelError as exc:
            raise EngineError(str(exc)) from exc
        finally:
            if not task.done():
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)
        yield PullProgress(status="success")

    return pull


def default_puller(state: AppState) -> Callable[[], Puller]:
    """What downloads an in-process model (the registry's pinned files)."""
    return lambda: onnx_puller()
