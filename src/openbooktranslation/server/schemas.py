"""Request and response models of the HTTP API (they make up the OpenAPI schema)."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime
from typing import TYPE_CHECKING, Annotated, Any, Literal, cast

from pydantic import BaseModel, ConfigDict, Field, JsonValue, SecretStr, StringConstraints

from openbooktranslation.appwindow import WindowMode
from openbooktranslation.engines.base import MAX_NOTE_CHARS, EngineCapabilities, HealthStatus
from openbooktranslation.engines.install.plan import InstallPlan
from openbooktranslation.engines.install.recipes import InstallRecipe
from openbooktranslation.model import BlockKind, BookFormat, InlineSpan
from openbooktranslation.pipeline.config import DialogueStyle, OutputFormat
from openbooktranslation.pipeline.events import EventType
from openbooktranslation.pipeline.glossary import GlossaryEntry
from openbooktranslation.pipeline.stages.metadata import (
    MAX_AUTHOR_CHARS,
    MAX_AUTHORS,
    MAX_TITLE_CHARS,
)
from openbooktranslation.qa import CheckName, Severity
from openbooktranslation.settings import LogLevel, SettingSource
from openbooktranslation.storage.bookinfo import CoverSource
from openbooktranslation.storage.repository import (
    BlockRecord,
    FindingRecord,
    FindingSummary,
    JobRecord,
    JobStatus,
    RevisionRecord,
    StageDurations,
    StatusCounts,
    TranslationStatus,
    UsageSummary,
)

if TYPE_CHECKING:
    from openbooktranslation.pipeline.jobs import AnalysisRun
    from openbooktranslation.pipeline.stages.analyze import AnalysisOutcome


class _In(BaseModel):
    model_config = ConfigDict(extra="forbid")


# ---------------------------------------------------------------- system


class HealthOut(BaseModel):
    status: Literal["ok"] = "ok"
    version: str
    engine_override: str | None = None
    """``fake`` when the server runs with ``--engine-override fake`` (tests, demos)."""
    app_window: bool = False
    """Whether the UI is shown in the app's own window (``obt launch``, ADR 0018): closing the
    last window stops the server, so the UI asks first while a translation runs."""


class EngineOut(BaseModel):
    id: str
    display_name: str
    subscription_based: bool
    setup_hint: str
    capabilities: EngineCapabilities
    cli_name: str | None = None
    """The vendor command the engine runs (``claude``, ``codex``, ``gemini``); only these
    engines take a ``cli_path`` setting."""
    configured: bool | None = None
    """Whether the engine looks set up, found without a health check: no request to the
    vendor, no plan request, no credential file read. ``claude-subscription``, ``codex-cli``,
    ``gemini-cli``: the command is found (setting, ``PATH``, standard folders);
    ``anthropic-api``: ``ANTHROPIC_API_KEY`` is set or a key is saved in the OS keychain;
    ``ollama``: the ``ollama`` command is found (``null`` for an ``OLLAMA_HOST`` on another
    computer without it); ``fake``: only under ``--engine-override fake``. ``null``: unknown
    (the health check tells). A health check may still find a configured engine signed out."""


class EngineHealthOut(BaseModel):
    engine: str
    status: HealthStatus
    message: str | None = None
    hint: str | None = None
    """What to do when the engine is not ready (the engine's hint, else its setup hint)."""
    can_start: bool = False
    """Installed but not running, and ``POST /api/engines/{engine_id}/start`` can start it
    (Ollama)."""
    checked_at: datetime
    cached: bool
    """``True`` when this is a cached result (health is checked at most every 30 s)."""


class ApiKeyIn(_In):
    """An API key to save in the OS keychain (ADR 0010). It is never echoed back."""

    key: SecretStr
    """20 to 400 printable ASCII characters, without spaces."""


class QuitOut(BaseModel):
    status: Literal["stopping"] = "stopping"


class UpdateOutcomeOut(BaseModel):
    """How the update before this start went (``obt launch --after-update``)."""

    ok: bool
    old_version: str | None = None
    new_version: str | None = None
    error: str | None = None
    """Why the update failed (the details are in ``logs/update.log``)."""
    at: datetime | None = None
    """When the helper finished (tells one update's notice from the next)."""
    action: Literal["update", "addon"] = "update"
    """What the helper did: an update, or an add-on install (ADR 0019)."""
    addon: str | None = None
    """The add-on installed, for ``action`` ``addon`` (``embed``, ``pdf``)."""


class UpdateOut(BaseModel):
    """The update status (ADR 0011). PyPI is asked only with ``?check=1`` or, with
    ``updates.auto`` true, when the last check is 24 hours old."""

    current: str
    """The installed version."""
    latest: str | None
    """A newer version found by a check in this run (``None``: none found, or not checked)."""
    method: Literal["uv-tool", "uvx", "editable", "other"]
    """How the app was installed; only ``uv-tool`` (the installer script) updates itself."""
    auto: bool | None
    """``updates.auto``: ``null`` means the user was not asked yet."""
    last_check: datetime | None
    checked: bool
    """Whether this request asked PyPI."""
    error: str | None = None
    """Why a check asked for with ``?check=1`` failed."""
    can_apply: bool
    """``POST /api/system/update/apply`` would update to ``latest``."""
    command: str
    """The command that updates this kind of install by hand."""
    after_update: UpdateOutcomeOut | None = None


class UpdateApplyOut(BaseModel):
    status: Literal["restarting"] = "restarting"


class RestartOut(BaseModel):
    status: Literal["restarting"] = "restarting"


class AddonOut(BaseModel):
    """An optional add-on of the app (one of the package's extras)."""

    name: Literal["embed", "pdf"]
    installed: bool
    size: int
    """About how many bytes it adds once installed."""


class AddonsOut(BaseModel):
    """The add-ons, and what this install can do by itself (ADR 0019)."""

    can_install: bool
    """``POST /api/system/addons/{name}/install`` works here: the installer's install."""
    can_restart: bool
    """``POST /api/system/restart`` works here: started by ``obt``, with its launcher found."""
    addons: list[AddonOut]


class PresetOut(BaseModel):
    name: str
    config: dict[str, Any]
    """The preset's pipeline configuration without the languages (they stay the project's)."""


# ---------------------------------------------------------------- settings (E12)


class TextSetting(BaseModel):
    """A read-only setting and where its value came from."""

    value: str
    source: SettingSource
    """``flag`` (command line), ``env`` (``OBT_*`` variable), ``file`` (``settings.yaml``) or
    ``default``."""


class NumberSetting(BaseModel):
    """A read-only numeric setting and where its value came from."""

    value: int
    source: SettingSource


class EngineSettingsOut(BaseModel):
    """Settings of one command-line engine."""

    cli_path: str | None = None
    """Where its tool is, when the user set it (else it is looked for on ``PATH`` and in the
    standard install folders)."""


class EngineSettingsIn(BaseModel):
    """New settings of one command-line engine."""

    model_config = ConfigDict(extra="ignore")

    cli_path: str | None = None
    """An absolute path to the tool or to its folder; ``null`` or empty: look for it again."""


class UpdateSettingsOut(BaseModel):
    """The opt-in update check (ADR 0011)."""

    auto: bool | None = None
    """``true``: check daily and update by itself; ``false``: only when asked; ``null``: the
    user was not asked yet (no automatic check)."""
    last_check: datetime | None = None
    """When PyPI was last asked (read-only)."""


class UpdateSettingsIn(BaseModel):
    model_config = ConfigDict(extra="ignore")

    auto: bool | None = None


class SettingsOut(BaseModel):
    """The app's resolved settings. The first group is editable with ``PUT /api/settings``."""

    default_engine: str | None
    """Engine of new projects (``None``: the preset's)."""
    default_model: str | None
    """Model of new projects (``None``: the preset's)."""
    default_target_language: str | None
    """Target language used when an import names none."""
    default_preset: str | None
    """Preset used when an import names none (``None``: ``fast``)."""
    max_upload_mb: int
    log_level: LogLevel
    pipeline_defaults: dict[str, Any]
    """A partial pipeline config applied over the preset of new projects (existing projects
    keep their ``pipeline.yaml``)."""
    engines: dict[str, EngineSettingsOut] = Field(default_factory=dict[str, EngineSettingsOut])
    """Per-engine settings, by engine id (only engines with something set)."""
    updates: UpdateSettingsOut = Field(default_factory=UpdateSettingsOut)
    onboarding_completed: bool
    """Whether the first-run assistant is done: finished, dismissed, or not needed because
    the install was already in use (it has projects or a ``default_engine``). ``false``: the
    web UI opens the assistant."""
    window: WindowMode
    """Where ``obt launch`` opens the app: ``app`` (its own window, when a Chromium-based
    browser is installed) or ``browser`` (a tab). Takes effect at the next start."""
    overridden: list[str]
    """Editable settings whose value comes from a flag or an environment variable, so an edit
    is saved but has no effect until it is removed there."""
    data_dir: TextSetting
    host: TextSetting
    port: NumberSetting
    """The configured port (``0``: a free port was picked at start)."""
    restart_required: bool = False
    """Whether the last change only takes effect after a restart (none of the editable
    settings needs one today)."""


class SettingsIn(BaseModel):
    """New values of the editable settings. Keys left out keep their value, ``null`` resets
    one to its default, and unknown keys are ignored (never written)."""

    model_config = ConfigDict(extra="ignore")

    default_engine: str | None = None
    default_model: str | None = None
    default_target_language: str | None = None
    default_preset: str | None = None
    max_upload_mb: int | None = None
    log_level: LogLevel | None = None
    pipeline_defaults: dict[str, Any] | None = None
    engines: dict[str, EngineSettingsIn | None] | None = None
    """Per-engine settings, merged by engine id: engines left out keep theirs, an engine set to
    ``null`` (or with ``cli_path: null``) loses them; ``engines: null`` resets every engine."""
    updates: UpdateSettingsIn | None = None
    """``{"auto": true|false|null}``; ``null`` (or ``updates: null``) means "not asked yet".
    ``last_check`` is kept."""
    onboarding_completed: bool | None = None
    """``true`` once the first-run assistant was finished or dismissed; ``null`` removes it
    from ``settings.yaml`` (it then depends on whether the install is in use)."""
    window: WindowMode | None = None
    """``app`` or ``browser``; ``null`` resets it to ``app``."""


# ---------------------------------------------------------------- projects


class JobOut(BaseModel):
    id: int
    status: JobStatus
    reason: str | None
    """Pause reason (``user``, ``rate_limited``, ``auth_required``) or failure message."""
    resume_after: datetime | None
    started_at: datetime
    finished_at: datetime | None
    scope: list[int] | None
    """Document indexes the job covers; ``None`` for the whole book."""
    blocks: list[str] | None
    """For a retranslation job: the blocks it translated."""
    engine: str | None
    model: str | None

    @classmethod
    def of(cls, job: JobRecord) -> JobOut:
        config: dict[str, Any] = job.config
        engine = _mapping(_mapping(config.get("pipeline")).get("engine"))
        engine_id = engine.get("id")
        model = engine.get("model")
        scope = config.get("scope")
        blocks = config.get("blocks")
        return cls(
            id=job.id,
            status=job.status,
            reason=job.reason,
            resume_after=job.resume_after,
            started_at=job.started_at,
            finished_at=job.finished_at,
            scope=_int_list(scope),
            blocks=_str_list(blocks),
            engine=engine_id if isinstance(engine_id, str) else None,
            model=model if isinstance(model, str) else None,
        )


def _mapping(value: object) -> dict[str, object]:
    if not isinstance(value, dict):
        return {}
    return cast("dict[str, object]", value)


def _int_list(value: object) -> list[int] | None:
    if not isinstance(value, list):
        return None
    items: list[object] = value  # pyright: ignore[reportUnknownVariableType]
    return [item for item in items if isinstance(item, int)]


def _str_list(value: object) -> list[str] | None:
    if not isinstance(value, list):
        return None
    items: list[object] = value  # pyright: ignore[reportUnknownVariableType]
    return [item for item in items if isinstance(item, str)]


class ProjectSummaryOut(BaseModel):
    slug: str
    title: str
    authors: list[str]
    source_format: BookFormat
    original_filename: str
    source_language: str | None
    target_language: str
    created_at: datetime
    updated_at: datetime
    progress: StatusCounts
    latest_job: JobOut | None
    cover_url: str | None = None
    """The cover to show (``GET .../cover``, with a ``?v=`` version that changes with the
    image): the one chosen for exports, else the book's own, else ``None``."""
    cover: CoverSource | None = None
    """Where the cover comes from: ``custom`` (chosen with ``PUT .../cover``) or ``found``
    (the book's own)."""
    chapters: int = 0
    """Documents with text to translate (for an EPUB, in the linear spine: the table of
    contents and non-linear documents such as footnotes do not count)."""
    translated_title: str | None = None
    """The title in the target language (suggested at import or by a job, or edited), or
    ``None`` while none is stored for it; ``title`` is always the original."""
    translated_authors: list[str] | None = None
    """The authors in the target language (transliterated when the scripts differ), with
    ``translated_title``; ``None`` while none are stored."""


class DocumentOut(BaseModel):
    idx: int
    href: str
    title: str | None
    blocks: int
    progress: StatusCounts
    tokens: int
    """Estimated source tokens of the document (the chunker's estimate), to weigh chapters
    in a time-left estimate."""
    tokens_done: int
    """The same, over blocks that are ``done`` or ``edited``."""


class EngineRef(BaseModel):
    id: str
    model: str


class BookMetadataOut(BaseModel):
    """The book's title and authors in the target language: they go inside the EPUB and DOCX
    exports and name every export."""

    language: str
    """The target language they are for."""
    title: str
    authors: list[str]
    origin: Literal["engine", "user"] | None
    """Suggested by the engine, edited by the user, or ``None``: the original title and
    authors (nothing stored for this language yet)."""
    updated_at: datetime | None
    file_stem: str
    """The name of the exports without the extension, e.g. ``"Fábulas - Esopo"``
    (``"<file_stem>.epub"``, ``"<file_stem>.bilingual.epub"``)."""


class AnalyzeOut(BaseModel):
    added: list[GlossaryEntry]
    """Entries added to ``glossary.yaml`` (``source: analyze``)."""
    proposed: int
    """Terms the engine proposed (terms already in the glossary are not added again)."""
    style_notes: str
    """Saved as ``stages.analyze.style_notes`` when not empty."""
    dialogue: DialogueStyle | None = None
    """Saved as ``stages.analyze.dialogue`` when the analysis chose one."""
    sampled_blocks: int
    sampled_tokens: int
    batches: int
    """Engine requests the sample was split into (``stages.analyze.batch_tokens``)."""

    @classmethod
    def of(cls, outcome: AnalysisOutcome) -> AnalyzeOut:
        return cls(
            added=list(outcome.added),
            proposed=outcome.proposed,
            style_notes=outcome.style_notes,
            dialogue=outcome.dialogue,
            sampled_blocks=outcome.sampled_blocks,
            sampled_tokens=outcome.sampled_tokens,
            batches=outcome.batches,
        )


class AnalysisRunOut(BaseModel):
    """The analysis ``POST .../analyze`` started in the background (the book's latest since
    the server started)."""

    status: Literal["running", "completed", "failed"]
    started_at: datetime
    finished_at: datetime | None
    result: AnalyzeOut | None
    """What it did, once ``completed``."""
    error: str | None
    """Why it ``failed``."""
    kind: str | None
    """The error's class: ``RateLimited``, ``AuthRequired``, ``EngineUnavailable``, ..."""
    hint: str | None
    """How to fix the error, when the engine says (a sign-in)."""

    @classmethod
    def of(cls, run: AnalysisRun) -> AnalysisRunOut:
        return cls(
            status=run.status,
            started_at=run.started_at,
            finished_at=run.finished_at,
            result=None if run.outcome is None else AnalyzeOut.of(run.outcome),
            error=run.error,
            kind=run.kind,
            hint=run.hint,
        )


class ProjectOut(ProjectSummaryOut):
    book_language: str | None
    engine: EngineRef
    """The engine configured in ``pipeline.yaml``."""
    output_formats: list[OutputFormat]
    """The export formats valid for this book."""
    documents: list[DocumentOut]
    tokens: int
    """Estimated source tokens of the whole book."""
    tokens_done: int
    """The same, over blocks that are ``done`` or ``edited``."""
    usage: UsageSummary
    analyzed_at: datetime | None
    """When the analyze stage last ran (``None``: never; a job then runs it first when
    ``stages.analyze.enabled``)."""
    analysis: AnalysisRunOut | None
    """The analysis started with ``POST .../analyze`` (``status: running`` while it runs), or
    ``None`` when none was started since the server started."""
    findings: FindingSummary
    """QA findings over the whole book."""
    metadata: BookMetadataOut
    """The title and authors in the target language (and the name of the exports)."""
    durations: StageDurations
    """How long the analysis, the translation and the review ran, over all the book's jobs,
    pauses left out; with the stage running now and since when (its time is not in the sums).
    Zero for books translated before this was recorded."""


# ---------------------------------------------------------------- quality (E07)


class DismissalOut(BaseModel):
    """Who marked a finding as fine for the current translation, and why."""

    by: Literal["user", "review"]
    """``user``: the "mark as fine" action; ``review``: the LLM review pass judged the
    finding a false alarm."""
    reason: str | None = None
    """The reviewer's explanation, in the target language (``null`` for the user's)."""
    engine: str | None = None
    model: str | None = None
    job_id: int | None = None
    created_at: datetime


class FindingOut(BaseModel):
    id: int
    block_id: str
    document_idx: int
    check: CheckName
    severity: Severity
    message: str
    """One or two sentences for a reader."""
    data: dict[str, JsonValue] = {}
    """The facts behind the message, per check: ``glossary`` {term, rendering};
    ``length_ratio`` {ratio, min, max}; ``placeholders`` {missing, extra} (lists of
    placeholders); ``untranslated`` {detected_language} (``null``: the text is identical to
    the original); ``artifacts`` {match}. Empty for findings stored before E12."""
    dismissed: bool = False
    """Marked as fine for the current translation: by the user (``PUT .../dismissals/{check}``)
    or by the LLM review pass (see ``dismissal``)."""
    dismissal: DismissalOut | None = None
    """Who marked it as fine, and why; ``null`` while it is not dismissed."""
    created_at: datetime

    @classmethod
    def of(cls, finding: FindingRecord) -> FindingOut:
        return cls.model_validate(finding.model_dump())


class RevisionOut(BaseModel):
    """A correction the LLM review pass made to a block."""

    old_text: str
    new_text: str
    job_id: int | None
    engine: str | None
    model: str | None
    created_at: datetime
    category: str | None
    """What was wrong: the categories of the review's edits, joined with ``, `` (``None`` for
    corrections made before the review answered with edits)."""
    severity: str | None
    """The highest severity of those edits: ``minor``, ``major`` or ``critical``."""
    reason: str | None
    """The reviewer's reasons, one per line, in the target language."""

    @classmethod
    def of(cls, revision: RevisionRecord) -> RevisionOut:
        return cls.model_validate(revision.model_dump(exclude={"id", "block_id"}))


class FindingPage(BaseModel):
    items: list[FindingOut]
    total: int
    """Findings matching the filters."""
    offset: int
    limit: int
    summary: FindingSummary
    """Counts of the document (or the whole book), whatever the check and severity filters."""


class QAOut(BaseModel):
    checked: int
    """Translated blocks checked."""
    findings: int
    """Findings, without the ones the user dismissed."""
    flagged: int
    """Blocks with at least one (not dismissed) finding."""
    summary: FindingSummary


class BlockOut(BaseModel):
    id: str
    document_idx: int
    seq: int
    kind: BlockKind
    locator: str
    source: str
    """Source text with placeholders (``⟦1⟧…⟦/1⟧``, ``⟦2/⟧``)."""
    spans: list[InlineSpan]
    """What each placeholder stands for (tag, attributes), for rendering chips."""
    translation: str | None
    status: TranslationStatus
    error: str | None
    attempts: int
    engine: str | None
    model: str | None
    updated_at: datetime | None
    findings: list[FindingOut]
    """The block's QA findings (E07)."""
    revision: RevisionOut | None
    """The latest correction of the LLM review pass, if any."""

    @classmethod
    def of(
        cls,
        block: BlockRecord,
        findings: Sequence[FindingRecord] = (),
        revision: RevisionRecord | None = None,
    ) -> BlockOut:
        return cls(
            id=block.id,
            document_idx=block.document_idx,
            seq=block.seq,
            kind=block.kind,
            locator=block.locator,
            source=block.source,
            spans=block.spans,
            translation=block.translation,
            status=block.status,
            error=block.error,
            attempts=block.attempts,
            engine=block.engine,
            model=block.model,
            updated_at=block.updated_at,
            findings=[FindingOut.of(finding) for finding in findings],
            revision=None if revision is None else RevisionOut.of(revision),
        )


class BlockPage(BaseModel):
    items: list[BlockOut]
    total: int
    """Blocks matching the filter in the whole document."""
    offset: int
    limit: int


class BlockEditIn(_In):
    text: str = Field(max_length=200_000)
    """The new translation, with every placeholder of the source."""


class RetranslateIn(_In):
    force: bool = False
    """Replace a manual edit. Without it, retranslating an ``edited`` block is a 409."""
    note: str | None = Field(default=None, max_length=MAX_NOTE_CHARS)
    """What was wrong, for the engine: sent with this block only, as reviewer guidance after
    the glossary and the context. Never stored."""
    model: str | None = Field(default=None, min_length=1, max_length=200)
    """Another model of the project's engine, for this retranslation only (``pipeline.yaml``
    is unchanged)."""


class RetranslateOut(BaseModel):
    block: BlockOut
    job: JobOut


class GlossaryDoc(_In):
    entries: list[GlossaryEntry]


class StartJobIn(_In):
    scope: list[int] | None = None
    """Document indexes to translate; omit (or ``null``) for the whole book."""


class ExportIn(_In):
    format: OutputFormat | None = None
    """Defaults to ``output.format`` from the pipeline configuration."""


class ExportFileOut(BaseModel):
    name: str
    size: int
    modified_at: datetime
    url: str
    """Where to download it (``?download=1`` for an attachment)."""


class ExportOut(ExportFileOut):
    format: OutputFormat
    total: int
    translated: int
    untranslated: int
    failed: int
    edited: int
    invalid: list[str]
    """Blocks whose translation broke the inline markup; they kept the source text."""
    pages: int | None = None
    """Page numbers in the e-reader optimized EPUB (``None``: not optimized, or no page
    numbers)."""
    cover: Literal["found", "custom", "none"] | None = None
    """The cover of the optimized EPUB or of the PDF: the book's own, the chosen one, or none
    (``None``: the output is neither an optimized EPUB nor a PDF)."""
    warnings: list[str] = []
    """Problems found while optimizing the EPUB for e-readers or rendering the PDF."""


# ---------------------------------------------------------------- title and authors (E16)


_Title = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=MAX_TITLE_CHARS)
]
_Author = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=MAX_AUTHOR_CHARS)
]


class BookMetadataIn(_In):
    """The title and authors chosen by the user (they are never replaced by a suggestion,
    unless asked to)."""

    title: _Title
    authors: list[_Author] = Field(max_length=MAX_AUTHORS)
    """In order; may be empty."""


class MetadataSuggestIn(_In):
    replace_edit: bool = False
    """Replace the title and authors the user edited (otherwise: 409 ``metadata_edited``)."""


class CoverOut(BaseModel):
    url: str
    """Where to get the image (it changes when the cover changes)."""
    media_type: Literal["image/jpeg", "image/png"]
    width: int
    height: int


# ---------------------------------------------------------------- SSE (documentation only)


class JobProgressCounts(BaseModel):
    done: int
    """``done`` and ``edited`` blocks."""
    failed: int
    pending: int
    """``pending`` and ``in_progress`` blocks."""
    total: int


class JobEvent(BaseModel):
    """Every later message of a job event stream (SSE ``event`` = ``type``, ``id`` = a
    per-server-run id for ``Last-Event-ID``)."""

    seq: int
    type: EventType
    project: str
    job_id: int | None
    at: datetime
    data: dict[str, Any]


class JobSnapshot(BaseModel):
    """First message of every job event stream (SSE ``event: snapshot``, no ``id``)."""

    project: str
    job: JobOut
    progress: JobProgressCounts
    """Counts over the job's scope."""
    running: bool
    """Whether this server runs the job right now (``False`` for a job left ``running`` by
    another process)."""
    recent_events: list[JobEvent] = Field(default_factory=list[JobEvent])
    """The job's latest ``chunk.completed``, ``job.started``, ``job.paused`` and
    ``job.resumed`` events this server still keeps, oldest first, so a new subscriber can show
    the speed and the time left at once. Empty when the stream resumes with ``Last-Event-ID``
    (the missed events follow the snapshot instead)."""


# ---------------------------------------------------------------- engine setup (E15)


class InstallRecipeOut(BaseModel):
    """An install command, as the consent dialog shows it (ADR 0012)."""

    id: str
    """Send it back in ``POST /api/engines/{id}/install``."""
    engine_id: str
    """The engine it sets up, or ``node`` for the Node.js prerequisite."""
    tool: str
    """The command it installs (``claude``, ``codex``, ``gemini``, ``ollama``, ``node``)."""
    vendor: str
    os: Literal["linux", "macos", "windows"]
    method: Literal["script", "winget", "brew", "npm"]
    command: str
    """Exactly what runs, as one line (quoted for the OS)."""
    documented_command: str
    """The command as the vendor's documentation shows it (to run by hand instead)."""
    requires: list[str]
    mode: Literal["background", "terminal"]
    """``background``: runs in the app, its output streams to ``/install/events``;
    ``terminal``: opens a terminal window (it needs a password or answers)."""
    source_url: str
    """The vendor page that documents the command."""
    note: str | None = None

    @classmethod
    def of(cls, recipe: InstallRecipe) -> InstallRecipeOut:
        return cls(
            id=recipe.id,
            engine_id=recipe.engine_id,
            tool=recipe.tool,
            vendor=recipe.vendor,
            os=recipe.os,
            method=recipe.method,
            command=recipe.command,
            documented_command=recipe.documented_command,
            requires=list(recipe.requires),
            mode=recipe.mode,
            source_url=recipe.source_url,
            note=recipe.note,
        )


class InstallPlanOut(BaseModel):
    """How the engine's tool would be installed on this computer."""

    engine: str
    status: Literal["recipe", "manual", "not_needed"]
    """``recipe``: ``recipe`` can run; ``manual``: nothing applies here, see ``manual_url``;
    ``not_needed``: the engine has nothing to install (``anthropic-api``, ``fake``)."""
    recipe: InstallRecipeOut | None = None
    next_recipe: InstallRecipeOut | None = None
    """Set when ``recipe`` installs a prerequisite (Node.js): the engine's own recipe, for
    after it. Ask for the plan again once the prerequisite is installed."""
    manual_url: str | None = None
    """The vendor's install instructions (the fallback)."""
    message: str
    simulated: bool = False
    """``True`` under ``--engine-override fake``: the recipe is a harmless simulation."""

    @classmethod
    def of(cls, plan: InstallPlan, *, simulated: bool = False) -> InstallPlanOut:
        return cls(
            engine=plan.engine_id,
            status=plan.status,
            recipe=None if plan.recipe is None else InstallRecipeOut.of(plan.recipe),
            next_recipe=None if plan.next_recipe is None else InstallRecipeOut.of(plan.next_recipe),
            manual_url=plan.manual_url,
            message=plan.message,
            simulated=simulated,
        )


class InstallIn(_In):
    recipe_id: str = Field(min_length=1, max_length=200)
    """The ``recipe.id`` of the current plan (409 ``plan_changed`` otherwise)."""


InstallOutStatus = Literal[
    "running", "succeeded", "failed", "cancelled", "timed_out", "terminal_opened", "not_opened"
]


class InstallOut(BaseModel):
    """An install: a background run, or a terminal window that was (or could not be) opened."""

    id: str | None
    """The run's id (the prefix of its SSE event ids); ``None`` for a ``terminal`` recipe."""
    engine: str
    recipe: InstallRecipeOut
    status: InstallOutStatus
    """Background: ``running``, then ``succeeded``, ``failed``, ``cancelled`` or ``timed_out``.
    Terminal: ``terminal_opened`` (follow the window, then check the engine's health) or
    ``not_opened`` (no terminal found: show ``recipe.command`` to copy)."""
    exit_code: int | None = None
    message: str | None = None
    tool_path: str | None = None
    """Where the tool was found after a successful install."""
    terminal: str | None = None
    """The terminal that was opened (``terminal`` recipes)."""
    started_at: datetime
    finished_at: datetime | None = None


class LoginOut(BaseModel):
    """The result of ``POST /api/engines/{id}/login``. The app never sees the window's
    output; it learns the result from ``GET /api/engines/{id}/health``."""

    engine: str
    opened: bool
    """Whether a terminal window was opened. ``False``: show ``command`` to copy."""
    command: str
    """The sign-in command with the tool's path, quoted for this OS."""
    terminal: str | None = None
    """The terminal used (``wt``, ``cmd``, ``Terminal.app``, ``gnome-terminal``, ...); ``fake``
    under ``--engine-override fake``, where nothing is opened."""
    instructions: str
    """What to do in the window."""


class StartOut(BaseModel):
    """The result of ``POST /api/engines/{id}/start``. Whether the engine then answers comes
    from ``GET /api/engines/{id}/health`` (poll it with ``fresh=true``)."""

    engine: str
    started: bool
    """Whether the program was started. ``False``: show ``message`` and ``command``."""
    command: str
    """What was started, or the command the user has to run (``sudo systemctl start ollama``
    for Ollama's Linux service)."""
    message: str


class ModelPullIn(_In):
    name: str = Field(min_length=1, max_length=200, pattern=r"^[A-Za-z0-9][A-Za-z0-9._\-/:]*$")
    """An Ollama model name, e.g. ``gemma3:4b``."""


class ModelPullOut(BaseModel):
    """An Ollama model download."""

    id: str
    """The prefix of its SSE event ids."""
    name: str
    status: Literal["running", "succeeded", "failed", "cancelled"]
    message: str | None = None
    started_at: datetime
    finished_at: datetime | None = None


class EmbeddingModelOut(BaseModel):
    """A model the in-process embedding provider can run (E17)."""

    name: str
    license: str
    size: int
    """Bytes to download (the ONNX graph and the tokenizer)."""
    downloaded: bool
    default: bool
    """The model used when ``embeddings.model`` is not set."""


class EmbeddingsOut(BaseModel):
    """What the embedding providers can do on this machine (E17, ADR 0017)."""

    extra_installed: bool
    """Whether the ``embed`` extra (ONNX Runtime) is installed: ``onnx`` needs it."""
    models_dir: str
    """Where in-process models are kept (``OBT_MODELS_DIR``, else the user cache)."""
    onnx_models: list[EmbeddingModelOut]
    ollama_default: str
    """The Ollama model used when ``embeddings.model`` is not set."""
    ollama_suggested: list[str]
    """Multilingual embedding models Ollama serves, the default first."""
    ollama_models: list[str] | None
    """The models the user's Ollama has; ``None`` when it does not answer."""


class EmbeddingDownloadIn(_In):
    name: str = Field(min_length=1, max_length=200)
    """A model of ``onnx_models``."""


class RecommendedModelOut(BaseModel):
    """The model the app offers to download first."""

    name: str
    size: str
    """Approximate download size, for display (``3.4 GB``)."""
    description: str
    installed: bool | None = None
    """Whether Ollama already has it (``None``: Ollama could not be asked)."""
