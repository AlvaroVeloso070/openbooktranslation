"""``ollama``: local models served by the user's own Ollama, over its REST API.

Requests go to ``OLLAMA_HOST`` (default ``http://127.0.0.1:11434``), the same variable the
``ollama`` command uses. Nothing leaves the machine unless the user points ``OLLAMA_HOST``
elsewhere. Environment proxy settings are ignored (``trust_env=False``), so book text sent to a
local Ollama never goes through an HTTP proxy. There are no credentials to handle.

- ``POST /api/chat`` with ``stream: false`` and ``format`` set to the JSON schema of the
  expected answer (structured outputs), plus ``options``: ``num_ctx`` so the prompt and the
  answer fit in the model's context window, and a low ``temperature`` (model defaults are
  tuned for chat; translation needs the placeholders and the JSON kept exactly).
- ``num_ctx`` is at least ``DEFAULT_NUM_CTX`` and grows, in steps of 8192, with the request
  (estimated prompt tokens plus room for the answer): the book analysis sends a large
  sample. It never exceeds the model's own context length, read once per model with
  ``POST /api/show``; a request that cannot fit is refused with an actionable message.
- ``GET /api/tags`` lists the installed models; :meth:`OllamaEngine.chat_models` (the model
  picker) and ``health()`` leave out the embedding-only ones (``bge-m3``, ``nomic-embed-text``:
  ``capabilities`` from ``POST /api/show`` without ``completion``), which cannot chat. A model
  whose capabilities are unknown (an older Ollama) is kept.
- The book analysis is split into calls of about :data:`ANALYSIS_BATCH_TOKENS` sample tokens
  (``analysis_batch_tokens`` capability): small models find more glossary terms that way.
- ``POST /api/pull`` downloads a model, streaming its progress as JSON lines
  (:meth:`OllamaEngine.pull_model`, E15-5).
- When Ollama is installed here but not running, ``health()`` says so (``can_start``) and the
  user can start it from the app. A translation or an analysis that finds it stopped starts it
  (once per engine, through :mod:`openbooktranslation.engines.install.start`), waits up to
  :data:`START_WAIT_SECONDS` for it to answer and sends its request again: the user asked to
  use Ollama. Nothing else runs the ``ollama`` command; ``health()`` never starts it.
- ``POST /api/generate`` with ``keep_alive: 0`` unloads a model from memory:
  :func:`release_loaded_models` does it, when the app stops, for every model this process sent a
  chat request to (Ollama would otherwise keep it loaded for its ``keep_alive``, 5 minutes by
  default, or for ever with ``OLLAMA_KEEP_ALIVE=-1``). Ollama itself keeps running: it is the
  user's, not ours.

Docs: https://docs.ollama.com/api/chat and https://docs.ollama.com/api/tags, checked
2026-12-04; https://docs.ollama.com/api/pull and https://docs.ollama.com/api/show, checked
2026-12-05; https://docs.ollama.com/api/generate (unload a model), checked 2026-12-06.
"""

from __future__ import annotations

import asyncio
import email.utils
import json
import logging
import math
import os
import sys
import time
from collections.abc import AsyncIterator, Callable, Mapping
from typing import Any, ClassVar, NamedTuple, cast
from urllib.parse import urlsplit

import httpx2
from pydantic import BaseModel

from openbooktranslation.engines.base import (
    TRANSLATION_OUTPUT_SCHEMA,
    Effort,
    EngineCapabilities,
    EngineHealth,
    HealthStatus,
    TranslationRequest,
    TranslationResult,
    Usage,
    render_user_message,
    vendor_model,
)
from openbooktranslation.engines.errors import (
    AuthRequired,
    EngineError,
    EngineUnavailable,
    InvalidOutput,
    InvalidOutputReason,
    RateLimited,
)
from openbooktranslation.engines.install.start import display, start_detached, start_plan
from openbooktranslation.engines.locate import find_cli
from openbooktranslation.engines.output import parse_json_output, parse_translation_output
from openbooktranslation.model import estimate_tokens

logger = logging.getLogger(__name__)

DEFAULT_HOST = "http://127.0.0.1:11434"
DEFAULT_PORT = 11434
LOCAL_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})
EXAMPLE_MODEL = "gemma4:e4b"
INSTALL_HINT = (
    "Install Ollama (https://ollama.com), start it (the app, or `ollama serve`) and pull a "
    f"model, e.g. `ollama pull {EXAMPLE_MODEL}`. Set OLLAMA_HOST if it does not listen on "
    f"{DEFAULT_HOST}."
)
START_HINT = (
    "Start Ollama (open it from the Start menu or your applications, or run `ollama serve`), "
    f"then check again. Set OLLAMA_HOST if it does not listen on {DEFAULT_HOST}."
)
MODEL_HINT = (
    "Set the engine's model to one of your installed Ollama models (see `ollama list`), "
    f"or install one with `ollama pull <model>` (e.g. `ollama pull {EXAMPLE_MODEL}`)."
)
AUTH_HINT = (
    "Ollama refused the request. For Ollama cloud models run `ollama signin`; if Ollama sits "
    "behind a proxy that needs a login, use a local Ollama instead."
)
CHAT_MODEL_HINT = (
    "Embedding models (such as bge-m3 or nomic-embed-text) cannot translate. Pick a chat model "
    f"(see `ollama list`), or install one with `ollama pull <model>` (e.g. "
    f"`ollama pull {EXAMPLE_MODEL}`)."
)
CONTEXT_HINT = (
    "Lower the analysis sample (stages.analyze.max_total_tokens) or the chunk size "
    "(stages.translate.chunk_tokens), or pick a model with a longer context."
)
DEFAULT_NUM_CTX = 16384
"""The smallest context window asked of Ollama (its own default is small for whole chunks)."""
NUM_CTX_STEP = 8192
"""``num_ctx`` grows in these steps, so that similar requests share a loaded model."""
PROMPT_TOKENS_MARGIN = 1.25
"""Our token estimate is rough (about four characters a token); models count differently."""
JSON_ANSWER_TOKENS = 8192
"""Room left for a ``complete_json`` answer (the analysis lists up to 150 terms)."""
ANALYSIS_BATCH_TOKENS = 6000
"""The book analysis is sent in calls of about this many sample tokens: small local models list
far fewer terms from one long sample than from several short ones."""
TRANSLATION_ANSWER_OVERHEAD = 1024
"""Room for the JSON around a translation, on top of twice the source's tokens."""
DEFAULT_TEMPERATURE = 0.3
DEFAULT_TIMEOUT_SECONDS = 1800.0
CONNECT_TIMEOUT_SECONDS = 10.0
HEALTH_TIMEOUT_SECONDS = 15.0
PULL_READ_TIMEOUT_SECONDS = 600.0
"""Longest silence accepted while a model downloads (Ollama sends progress continuously)."""
UNLOAD_TIMEOUT_SECONDS = 5.0
"""How long the app waits for Ollama to unload a model when it stops."""
START_WAIT_SECONDS = 30.0
"""How long a request waits for an Ollama it started to answer."""
START_POLL_SECONDS = 0.5
PROBE_TIMEOUT_SECONDS = 2.0
"""How long "does Ollama answer?" waits, while it starts."""
_SHOWN_MODELS = 5

RECOMMENDED_MODEL = "gemma4:e4b"
"""The model the app offers to download first: Google's Gemma 4 E4B (about 6.6 GB for the
Q4_K_M build Ollama serves, a 128K context, many languages), small enough for most laptops and
checked live on a whole book (analysis and translation). Chosen from
https://ollama.com/library/gemma4 on 2026-12-05."""
RECOMMENDED_MODEL_SIZE = "6.6 GB"
RECOMMENDED_MODEL_DESCRIPTION = (
    "Gemma 4 E4B by Google: a small multilingual model that runs on most computers."
)


class _ModelShow(NamedTuple):
    """What ``POST /api/show`` says about one model."""

    context_length: int | None
    capabilities: frozenset[str] | None
    """``completion``, ``embedding``, ``tools``...; ``None`` when Ollama does not say."""

    def chats(self) -> bool:
        """Whether the model can answer ``/api/chat`` (assumed when unknown)."""
        return self.capabilities is None or "completion" in self.capabilities


_UNKNOWN_SHOW = _ModelShow(context_length=None, capabilities=None)


def _parse_show(response: httpx2.Response) -> _ModelShow:
    try:
        data: Any = response.json() if response.status_code == 200 else None
    except ValueError:
        data = None
    if not isinstance(data, dict):
        return _UNKNOWN_SHOW
    entry = cast(dict[str, Any], data)
    length: int | None = None
    info = entry.get("model_info")
    if isinstance(info, dict):
        for key, value in cast(dict[str, Any], info).items():
            if key.endswith(".context_length") and isinstance(value, int) and value > 0:
                length = value
                break
    raw = entry.get("capabilities")
    capabilities = (
        frozenset(item for item in cast(list[Any], raw) if isinstance(item, str))
        if isinstance(raw, list)
        else None
    )
    return _ModelShow(context_length=length, capabilities=capabilities)


class PullProgress(BaseModel):
    """One progress report of a model download (``POST /api/pull``)."""

    status: str
    """Ollama's status text (``pulling manifest``, ``pulling <digest>``, ``verifying sha256
    digest``, ``writing manifest``, ``success``)."""
    digest: str | None = None
    total: int | None = None
    """Bytes of the layer being downloaded."""
    completed: int | None = None
    """Bytes of it downloaded so far."""


def ollama_base_url(value: str | None) -> str:
    """The base URL for an ``OLLAMA_HOST`` value (``host``, ``host:port``, ``:port`` or a URL).

    No scheme means ``http``; no port means 11434 (443 for ``https``); the bind-all addresses
    ``0.0.0.0`` and ``::`` mean this machine.
    """
    text = (value or "").strip()
    if not text:
        return DEFAULT_HOST
    if "://" not in text:
        text = f"http://{text}"
    parts = urlsplit(text)
    scheme = parts.scheme.lower() or "http"
    host = parts.hostname or "127.0.0.1"
    if host in ("0.0.0.0", "::"):  # noqa: S104 - a client address, not a bind address
        host = "127.0.0.1"
    port = parts.port or (443 if scheme == "https" else DEFAULT_PORT)
    if ":" in host:
        host = f"[{host}]"
    return f"{scheme}://{host}:{port}{parts.path.rstrip('/')}"


def find_ollama(env: Mapping[str, str] | None = None) -> str | None:
    """Where the ``ollama`` command is (``PATH``, then its standard folders), or ``None``.
    Only checks that the file exists; the engine never runs it."""
    tool = find_cli("ollama", env=env)
    return None if tool is None else tool.path


Starter = Callable[[str], str]
"""Starts the Ollama whose command is the given path and returns what ran; raises ``OSError``
when it cannot run, :class:`EngineUnavailable` when only the user can start it."""


def start_ollama(path: str) -> str:
    """Start the Ollama whose command is ``path``, detached (its app where it has one)."""
    plan = start_plan(path, sys.platform)
    if plan.manual is not None:
        raise EngineUnavailable(
            f"Ollama is installed but not running. Start it with `{plan.manual}` (it asks for "
            "your password), then try again."
        )
    start_detached(plan.argv, sys.platform)
    return display(plan, sys.platform)


class _NotRunning(EngineUnavailable):
    """Nothing accepted the connection at the Ollama URL (reported as
    :class:`EngineUnavailable`)."""


def _int(value: Any) -> int:
    return value if isinstance(value, int) else 0


def _error_text(response: httpx2.Response) -> str:
    try:
        data = response.json()
    except ValueError:
        return response.text[:300] or response.reason_phrase
    if isinstance(data, dict):
        error = cast(dict[str, Any], data).get("error")
        if isinstance(error, str):
            return error[:300]
    return response.text[:300]


def _model_names(data: Any) -> list[str]:
    models = cast(dict[str, Any], data).get("models") if isinstance(data, dict) else None
    names: list[str] = []
    for entry in cast(list[Any], models) if isinstance(models, list) else []:
        name = cast(dict[str, Any], entry).get("name") if isinstance(entry, dict) else None
        if isinstance(name, str):
            names.append(name)
    return names


def _pull_progress(line: str, name: str) -> PullProgress | None:
    """One JSON line of a ``/api/pull`` stream; raises :class:`EngineError` for an error."""
    text = line.strip()
    if not text:
        return None
    try:
        data = json.loads(text)
    except ValueError:
        return None
    if not isinstance(data, dict):
        return None
    entry = cast(dict[str, Any], data)
    error = entry.get("error")
    if error is not None:
        raise EngineError(f"Ollama could not download {name!r}: {str(error)[:300]}")
    status = entry.get("status")
    if not isinstance(status, str):
        return None
    total = entry.get("total")
    completed = entry.get("completed")
    digest = entry.get("digest")
    return PullProgress(
        status=status,
        digest=digest if isinstance(digest, str) else None,
        total=total if isinstance(total, int) else None,
        completed=completed if isinstance(completed, int) else None,
    )


def _same_model(wanted: str, installed: str) -> bool:
    if wanted == installed:
        return True
    return ":" not in wanted and installed == f"{wanted}:latest"


class OllamaEngine:
    """Translate with a local model served by Ollama."""

    id: ClassVar[str] = "ollama"
    capabilities: ClassVar[EngineCapabilities] = EngineCapabilities(
        structured_output=True,
        reports_usage=True,
        supports_effort=False,
        subscription_based=False,
        analysis_batch_tokens=ANALYSIS_BATCH_TOKENS,
        review_scope="all",
    )

    def __init__(
        self,
        *,
        concurrency: int = 1,
        default_model: str | None = None,
        host: str | None = None,
        num_ctx: int | None = DEFAULT_NUM_CTX,
        temperature: float | None = DEFAULT_TEMPERATURE,
        timeout: float = DEFAULT_TIMEOUT_SECONDS,
        transport: httpx2.AsyncBaseTransport | None = None,
        env: Mapping[str, str] | None = None,
        clock: Callable[[], float] = time.time,
        locate: Callable[[], str | None] | None = None,
        autostart: bool = True,
        starter: Starter = start_ollama,
        start_wait: float = START_WAIT_SECONDS,
    ) -> None:
        if concurrency < 1:
            raise ValueError("concurrency must be >= 1")
        self.concurrency = concurrency
        self.default_model = default_model
        """Used when the pipeline's model is a Claude id or empty; ``None``: no default."""
        environ = os.environ if env is None else env
        self.base_url = ollama_base_url(host if host is not None else environ.get("OLLAMA_HOST"))
        self.num_ctx = num_ctx
        """Smallest context window asked of Ollama, raised per request when the request needs
        more; ``None``: never set it (Ollama's own setting applies)."""
        self.temperature = temperature
        """Sampling temperature; ``None``: the model's default."""
        self._shown: dict[str, _ModelShow] = {}
        """Model → what ``/api/show`` said about it (context length, capabilities)."""
        self.timeout = timeout
        self._transport = transport
        self._clock = clock
        self._env = env
        self._locate = locate
        """Where the ``ollama`` command is (default :func:`find_ollama`), asked when Ollama
        does not answer: installed but not running is not "not installed"."""
        self.autostart = autostart
        """Start a local Ollama that is installed but not running when a request needs it."""
        self._starter = starter
        self.start_wait = start_wait
        self._start_lock = asyncio.Lock()
        self._start_tried = False
        self._semaphore = asyncio.Semaphore(concurrency)

    # ---------------------------------------------------------------- protocol

    async def health(self) -> EngineHealth:
        try:
            async with self._client(HEALTH_TIMEOUT_SECONDS) as client:
                response = await client.get("/api/tags")
        except httpx2.TransportError:
            return self._unreachable()
        if response.status_code in (401, 403):
            return EngineHealth(
                status=HealthStatus.AUTH_REQUIRED,
                message=f"Ollama refused the request ({response.status_code}).",
                hint=AUTH_HINT,
            )
        if response.status_code != 200:
            return EngineHealth(
                status=HealthStatus.ERROR,
                message=f"Ollama error ({response.status_code}): {_error_text(response)}",
            )
        try:
            names = _model_names(response.json())
        except ValueError:
            return EngineHealth(status=HealthStatus.ERROR, message="Ollama sent invalid JSON.")
        if not names:
            return EngineHealth(
                status=HealthStatus.ERROR,
                message="Ollama is running, but no model is installed.",
                hint=MODEL_HINT,
            )
        wanted = self.default_model
        if wanted is not None and not any(_same_model(wanted, name) for name in names):
            return EngineHealth(
                status=HealthStatus.ERROR,
                message=f"The model {wanted!r} is not installed in Ollama.",
                hint=f"Run `ollama pull {wanted}`.",
            )
        chat = await self._only_chat(names)
        if not chat:
            return EngineHealth(
                status=HealthStatus.ERROR,
                message="Ollama is running, but only embedding models are installed "
                f"({', '.join(names[:_SHOWN_MODELS])}); translation needs a chat model.",
                hint=CHAT_MODEL_HINT,
            )
        if wanted is not None and not any(_same_model(wanted, name) for name in chat):
            return EngineHealth(
                status=HealthStatus.ERROR,
                message=f"The model {wanted!r} is an embedding model: it cannot translate.",
                hint=CHAT_MODEL_HINT,
            )
        names = chat
        shown = ", ".join(names[:_SHOWN_MODELS])
        if len(names) > _SHOWN_MODELS:
            shown += f", … ({len(names)} models)"
        return EngineHealth.ok(f"Ollama is running. Installed models: {shown}.")

    def configured(self) -> bool | None:
        """``True`` when the ``ollama`` command is found here (running or not); else
        ``False`` for an Ollama expected on this computer, and ``None`` (unknown without
        asking it) for one on another host. Sends no request and never starts Ollama."""
        if self.command_path() is not None:
            return True
        return False if self.is_local else None

    def _unreachable(self) -> EngineHealth:
        """Health when nothing answers at :attr:`base_url`: ``not_installed`` (the UI offers
        to install it) only when the ``ollama`` command is nowhere to be found."""
        path = self.command_path()
        if path is None:
            return EngineHealth(
                status=HealthStatus.NOT_INSTALLED,
                message=f"Ollama is not reachable at {self.base_url}.",
                hint=INSTALL_HINT,
            )
        return EngineHealth(
            status=HealthStatus.ERROR,
            message=f"Ollama is installed ({path}) but not running: nothing answers at "
            f"{self.base_url}.",
            hint=START_HINT,
            can_start=self.is_local,
        )

    def command_path(self) -> str | None:
        """Where the ``ollama`` command is (``None``: not installed here)."""
        if self._locate is not None:
            return self._locate()
        return find_ollama(self._env)

    @property
    def is_local(self) -> bool:
        """Whether :attr:`base_url` is this machine (so starting Ollama here can help)."""
        host = urlsplit(self.base_url).hostname or ""
        return host in LOCAL_HOSTS

    async def installed_models(self) -> list[str]:
        """Names of the installed models (``GET /api/tags``), for the model picker.

        Raises :class:`EngineUnavailable` when Ollama cannot be reached or answers with an
        error.
        """
        try:
            async with self._client(HEALTH_TIMEOUT_SECONDS) as client:
                response = await client.get("/api/tags")
        except httpx2.TransportError:
            raise EngineUnavailable(f"Ollama is not reachable at {self.base_url}.") from None
        if response.status_code != 200:
            raise EngineUnavailable(
                f"Ollama error ({response.status_code}): {_error_text(response)}"
            )
        try:
            return _model_names(response.json())
        except ValueError:
            raise EngineUnavailable("Ollama sent invalid JSON.") from None

    async def chat_models(self) -> list[str]:
        """The installed models that can chat (embedding models left out), for the model picker.

        Raises :class:`EngineUnavailable` like :meth:`installed_models`.
        """
        return await self._only_chat(await self.installed_models())

    async def _only_chat(self, names: list[str]) -> list[str]:
        shown = await asyncio.gather(*(self._show(name) for name in names))
        return [name for name, show in zip(names, shown, strict=True) if show.chats()]

    async def pull_model(self, name: str) -> AsyncIterator[PullProgress]:
        """Download ``name`` into Ollama (``POST /api/pull``), yielding its progress.

        The last report has the status ``success``. Raises :class:`EngineUnavailable` when
        Ollama cannot be reached (with the install/start hint) or stops answering, and
        :class:`EngineError` when Ollama reports an error (an unknown model, a full disk...).
        """
        body = {"model": name, "stream": True}
        timeout = httpx2.Timeout(PULL_READ_TIMEOUT_SECONDS, connect=CONNECT_TIMEOUT_SECONDS)
        try:
            async with (
                httpx2.AsyncClient(
                    base_url=self.base_url,
                    transport=self._transport,
                    timeout=timeout,
                    trust_env=False,
                ) as client,
                client.stream("POST", "/api/pull", json=body) as response,
            ):
                if response.status_code != 200:
                    await response.aread()
                    raise EngineError(
                        f"Ollama could not download {name!r} "
                        f"({response.status_code}): {_error_text(response)}"
                    )
                success = False
                async for line in response.aiter_lines():
                    progress = _pull_progress(line, name)
                    if progress is None:
                        continue
                    success = success or progress.status == "success"
                    yield progress
                if not success:
                    raise EngineUnavailable(f"Ollama stopped before {name!r} was downloaded.")
        except httpx2.TimeoutException as exc:
            raise EngineUnavailable(
                f"Ollama stopped answering while downloading {name!r} ({type(exc).__name__})."
            ) from exc
        except httpx2.TransportError as exc:
            raise EngineUnavailable(
                f"Could not reach Ollama at {self.base_url} ({type(exc).__name__}). " + INSTALL_HINT
            ) from exc

    async def translate(self, req: TranslationRequest) -> TranslationResult:
        model = self._model(req.model)
        content, usage, served_by = await self._chat(
            model=model,
            system=req.system,
            user=render_user_message(req),
            schema=TRANSLATION_OUTPUT_SCHEMA,
            answer_tokens=2 * sum(estimate_tokens(block.text) for block in req.blocks)
            + TRANSLATION_ANSWER_OVERHEAD,
        )
        translations = parse_translation_output(content, req)
        return TranslationResult(translations=translations, usage=usage, model=served_by)

    async def complete_json[M: BaseModel](
        self,
        system: str,
        user: str,
        schema: type[M],
        *,
        model: str | None = None,
        effort: Effort | None = None,
    ) -> M:
        content, _, _ = await self._chat(
            model=self._model(model),
            system=system,
            user=user,
            schema=schema.model_json_schema(),
            answer_tokens=JSON_ANSWER_TOKENS,
        )
        return parse_json_output(content, schema)

    # ---------------------------------------------------------------- internals

    def _model(self, requested: str | None) -> str:
        model = vendor_model(requested) or self.default_model
        if model is None:
            raise EngineError(f"No Ollama model is selected. {MODEL_HINT}")
        return model

    def _client(self, timeout: float) -> httpx2.AsyncClient:
        return httpx2.AsyncClient(
            base_url=self.base_url,
            transport=self._transport,
            timeout=httpx2.Timeout(timeout, connect=CONNECT_TIMEOUT_SECONDS),
            trust_env=False,
        )

    async def _num_ctx(
        self, base: int, *, model: str, system: str, user: str, answer_tokens: int
    ) -> int:
        """The context window for one request, at least ``base`` (see the module docstring)."""
        needed = math.ceil(estimate_tokens(system + user) * PROMPT_TOKENS_MARGIN) + answer_tokens
        if needed <= base:
            return base
        limit = await self._context_length(model)
        if limit is not None and needed > limit:
            raise EngineError(
                f"This request needs about {needed} tokens of context, but the Ollama model "
                f"{model!r} holds {limit}. {CONTEXT_HINT}"
            )
        size = math.ceil(needed / NUM_CTX_STEP) * NUM_CTX_STEP
        return size if limit is None else min(size, limit)

    async def _context_length(self, model: str) -> int | None:
        """The model's context length (``POST /api/show``), cached; ``None`` when unknown."""
        return (await self._show(model)).context_length

    async def _show(self, model: str) -> _ModelShow:
        """What ``POST /api/show`` says about ``model``, cached (unknown when it fails)."""
        cached = self._shown.get(model)
        if cached is not None:
            return cached
        try:
            async with self._client(HEALTH_TIMEOUT_SECONDS) as client:
                response = await client.post("/api/show", json={"model": model})
        except httpx2.TransportError:
            return _UNKNOWN_SHOW  # not cached: asked again once Ollama answers
        shown = _parse_show(response)
        self._shown[model] = shown
        return shown

    async def _chat(
        self,
        *,
        model: str,
        system: str,
        user: str,
        schema: Mapping[str, Any],
        answer_tokens: int,
    ) -> tuple[str, Usage, str]:
        """One chat request; when Ollama is installed here but stopped, start it and send the
        request again."""
        try:
            return await self._chat_once(
                model=model, system=system, user=user, schema=schema, answer_tokens=answer_tokens
            )
        except _NotRunning as exc:
            failure = exc
        if await self._start_stopped():
            try:
                return await self._chat_once(
                    model=model,
                    system=system,
                    user=user,
                    schema=schema,
                    answer_tokens=answer_tokens,
                )
            except _NotRunning as exc:
                failure = exc
        raise EngineUnavailable(failure.message) from failure.__cause__

    async def _start_stopped(self) -> bool:
        """Start Ollama when it is installed here but nothing answers; whether it answers now.

        Concurrent requests wait for one start; an engine tries once (a second failure is
        reported as it is). Raises :class:`EngineUnavailable` when it started but never
        answered, or when only the user can start it.
        """
        if not self.autostart or not self.is_local:
            return False
        async with self._start_lock:
            if await self._answers():
                return True  # another request started it meanwhile
            if self._start_tried:
                return False
            self._start_tried = True
            path = self.command_path()
            if path is None:
                return False
            try:
                command = self._starter(path)
            except OSError as exc:
                logger.warning("Could not start Ollama (%s): %s", path, exc)
                return False
            logger.info("Ollama was not running; started it: %s", command)
            loop = asyncio.get_running_loop()
            deadline = loop.time() + self.start_wait
            while not await self._answers():
                if loop.time() >= deadline:
                    raise EngineUnavailable(
                        f"Ollama was started ({command}) but did not answer at {self.base_url} "
                        f"within {self.start_wait:g} s. " + START_HINT
                    )
                await asyncio.sleep(START_POLL_SECONDS)
            return True

    async def _answers(self) -> bool:
        """Whether anything answers at :attr:`base_url` (any HTTP response counts)."""
        try:
            async with httpx2.AsyncClient(
                base_url=self.base_url,
                transport=self._transport,
                timeout=PROBE_TIMEOUT_SECONDS,
                trust_env=False,
            ) as client:
                await client.get("/api/tags")
        except httpx2.TransportError:
            return False
        return True

    async def _chat_once(
        self,
        *,
        model: str,
        system: str,
        user: str,
        schema: Mapping[str, Any],
        answer_tokens: int,
    ) -> tuple[str, Usage, str]:
        body: dict[str, Any] = {
            "model": model,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
            "format": dict(schema),
            "stream": False,
        }
        options: dict[str, Any] = {}
        if self.num_ctx is not None:
            options["num_ctx"] = await self._num_ctx(
                self.num_ctx, model=model, system=system, user=user, answer_tokens=answer_tokens
            )
        if self.temperature is not None:
            options["temperature"] = self.temperature
        if options:
            body["options"] = options
        # Recorded before the request: one cancelled mid-flight (Quit) still loaded the model.
        _loaded[(self.base_url, model)] = self
        async with self._semaphore:
            try:
                async with self._client(self.timeout) as client:
                    response = await client.post("/api/chat", json=body)
            except httpx2.TimeoutException as exc:
                raise EngineUnavailable(
                    f"Ollama did not answer within {self.timeout:g} s ({type(exc).__name__})."
                ) from exc
            except httpx2.ConnectError as exc:
                raise _NotRunning(
                    f"Could not reach Ollama at {self.base_url} ({type(exc).__name__}). "
                    + INSTALL_HINT
                ) from exc
            except httpx2.TransportError as exc:
                raise EngineUnavailable(
                    f"Could not reach Ollama at {self.base_url} ({type(exc).__name__}). "
                    + INSTALL_HINT
                ) from exc
        if response.status_code != 200:
            raise self._map_status(response, model)
        try:
            data = cast(dict[str, Any], response.json())
            message = cast(dict[str, Any], data["message"])
            content = message["content"]
        except (ValueError, KeyError, TypeError) as exc:
            raise InvalidOutput(
                InvalidOutputReason.BAD_SHAPE, "Ollama sent an unexpected response"
            ) from exc
        if not isinstance(content, str):
            raise InvalidOutput(InvalidOutputReason.BAD_SHAPE, "Ollama sent no message content")
        if data.get("done_reason") == "length":
            raise InvalidOutput(
                InvalidOutputReason.TRUNCATED,
                "the answer hit the length limit (try a smaller chunk or a larger num_ctx)",
            )
        if not content.strip():
            raise InvalidOutput(InvalidOutputReason.NO_OUTPUT, "the model returned no text")
        usage = Usage(
            input_tokens=_int(data.get("prompt_eval_count")),
            output_tokens=_int(data.get("eval_count")),
        )
        served_by = data.get("model")
        return content, usage, served_by if isinstance(served_by, str) else model

    async def unload(self, model: str) -> bool:
        """Ask Ollama to unload ``model`` from memory; whether it agreed. Never raises."""
        body = {"model": model, "keep_alive": 0}
        try:
            async with self._client(UNLOAD_TIMEOUT_SECONDS) as client:
                response = await client.post("/api/generate", json=body)
        except httpx2.HTTPError as exc:
            logger.debug("could not unload Ollama model %r: %s", model, type(exc).__name__)
            return False
        if response.status_code != 200:
            logger.debug(
                "Ollama did not unload %r (%s): %s",
                model,
                response.status_code,
                _error_text(response),
            )
            return False
        return True

    def _map_status(self, response: httpx2.Response, model: str) -> EngineError:
        status = response.status_code
        detail = _error_text(response)
        if status == 404:
            return EngineError(
                f"Ollama has no model {model!r} ({detail}). Run `ollama pull {model}`, "
                "or pick an installed model (`ollama list`)."
            )
        if status in (401, 403):
            return AuthRequired(f"Ollama refused the request ({status}): {detail}", hint=AUTH_HINT)
        if status == 429:
            return RateLimited(
                f"Ollama rate limit reached: {detail}",
                retry_after=self._retry_after(response.headers.get("retry-after")),
            )
        if status >= 500:
            return EngineUnavailable(f"Ollama error ({status}): {detail}")
        if "does not support chat" in detail.lower():
            return EngineError(
                f"The Ollama model {model!r} is an embedding model: it cannot translate. "
                + CHAT_MODEL_HINT
            )
        if "context length" in detail.lower():
            return EngineError(f"Ollama error ({status}): {detail}. {CONTEXT_HINT}")
        return EngineError(f"Ollama error ({status}): {detail}")

    def _retry_after(self, header: str | None) -> float | None:
        if not header:
            return None
        try:
            return max(0.0, float(header))
        except ValueError:
            pass
        try:
            when = email.utils.parsedate_to_datetime(header)
        except (TypeError, ValueError):
            return None
        return max(0.0, when.timestamp() - self._clock())


_loaded: dict[tuple[str, str], OllamaEngine] = {}
"""``(Ollama URL, model)`` → the last engine that sent that model a chat request, in this
process: what :func:`release_loaded_models` unloads."""


async def release_loaded_models() -> None:
    """Ask Ollama to unload every model this process used (when the app stops).

    Best effort: an Ollama that is gone, slow or refuses is ignored, so stopping never fails
    or waits much longer than :data:`UNLOAD_TIMEOUT_SECONDS`. Ollama itself keeps running.
    """
    entries = list(_loaded.items())
    _loaded.clear()
    if not entries:
        return
    results = await asyncio.gather(
        *(engine.unload(model) for (_, model), engine in entries),
        return_exceptions=True,
    )
    unloaded = sum(1 for result in results if result is True)
    if unloaded:
        logger.info("unloaded %d Ollama model(s) from memory", unloaded)
