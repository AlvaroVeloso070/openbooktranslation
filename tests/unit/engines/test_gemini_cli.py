"""``gemini-cli``: lockdown (arguments, workspace settings, system prompt), stream-json parsing,
error mapping and health, against a stub ``gemini`` executable (never the real CLI)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from pydantic import BaseModel

from openbooktranslation.engines import gemini_cli
from openbooktranslation.engines.base import BlockIn, HealthStatus, TranslationRequest, Usage
from openbooktranslation.engines.errors import (
    AuthRequired,
    EngineError,
    EngineUnavailable,
    InvalidOutput,
    InvalidOutputReason,
    RateLimited,
)
from openbooktranslation.engines.gemini_cli import (
    AUTH_HINT,
    INSTALL_HINT,
    NO_MCP_SERVERS,
    PROBE_MODEL,
    PROMPT_FLAG_TEXT,
    WORKSPACE_SETTINGS,
    GeminiCliEngine,
    build_args,
)
from tests.helpers.cli_events import GEMINI_AUTH_STDERR, GEMINI_MODEL, gemini_success
from tests.helpers.stub_cli import StubCli, recorded

SYSTEM = "Translate from English to French."
REQUEST = TranslationRequest(
    system=SYSTEM,
    model="claude-opus-5-5",
    blocks=[BlockIn(id="b1", text="Good ⟦1⟧night⟦/1⟧.")],
)
GOOD = json.dumps({"translations": [{"id": "b1", "text": "Bonne ⟦1⟧nuit⟦/1⟧."}]})
ISOLATION_ENV = [
    "GEMINI_SYSTEM_MD",
    "GEMINI_CLI_TRUST_WORKSPACE",
    "GEMINI_TELEMETRY_ENABLED",
    "NO_COLOR",
]


@pytest.fixture
def stub(tmp_path: Path) -> StubCli:
    stub = StubCli("gemini", root=tmp_path)
    stub.record_env = ISOLATION_ENV
    return stub.set()


def engine_for(stub: StubCli, **kwargs: object) -> GeminiCliEngine:
    return GeminiCliEngine(which=stub.which, **kwargs)  # type: ignore[arg-type]


def event(**fields: object) -> str:
    return json.dumps(fields)


# ---------------------------------------------------------------- command line


def test_args_are_headless_and_tool_less() -> None:
    args = build_args(executable="/bin/gemini", model=None)
    assert args[0] == "/bin/gemini"
    assert args[args.index("--output-format") + 1] == "stream-json"
    assert args[args.index("--approval-mode") + 1] == "default"
    assert args[args.index("--extensions") + 1] == "none"
    assert args[args.index("--allowed-mcp-server-names") + 1] == NO_MCP_SERVERS
    assert args[-2:] == ["--prompt", PROMPT_FLAG_TEXT]
    assert "--model" not in args
    assert not {"--yolo", "-y", "--sandbox", "--include-directories"} & set(args)


def test_args_with_model() -> None:
    args = build_args(executable="gemini", model="pro")
    assert args[args.index("--model") + 1] == "pro"


def test_workspace_settings_switch_features_off() -> None:
    assert WORKSPACE_SETTINGS["tools"]["core"] == []
    assert "run_shell_command" in WORKSPACE_SETTINGS["tools"]["exclude"]
    assert WORKSPACE_SETTINGS["skills"] == {"enabled": False}
    assert WORKSPACE_SETTINGS["privacy"] == {"usageStatisticsEnabled": False}
    assert WORKSPACE_SETTINGS["telemetry"] == {"enabled": False}


# ---------------------------------------------------------------- translate


async def test_translate_runs_an_isolated_headless_call(stub: StubCli) -> None:
    stub.set(stdout=gemini_success(GOOD, chunks=3))

    result = await engine_for(stub).translate(REQUEST)

    assert result.translations == {"b1": "Bonne ⟦1⟧nuit⟦/1⟧."}
    assert result.usage == Usage(input_tokens=1400, output_tokens=192, cache_read_tokens=1000)
    assert result.model == GEMINI_MODEL
    [call] = stub.calls()
    assert "--model" not in call["argv"]  # a Claude model id is not sent to Gemini
    assert call["argv"][-2:] == ["--prompt", PROMPT_FLAG_TEXT]
    assert '"id": "b1"' in call["stdin"]
    assert SYSTEM not in call["stdin"]  # the system prompt goes in GEMINI_SYSTEM_MD
    cwd = Path(call["cwd"])
    assert cwd.name.startswith("obt-gemini-")
    assert not cwd.exists()
    assert call["files"]["system.md"] == SYSTEM
    assert json.loads(call["files"][".gemini/settings.json"]) == WORKSPACE_SETTINGS
    env = call["env"]
    # cwd is the child's real one: on macOS /var/folders/... is /private/var/folders/...
    assert Path(env.pop("GEMINI_SYSTEM_MD")).resolve() == (cwd / "system.md").resolve()
    assert env == {
        "GEMINI_CLI_TRUST_WORKSPACE": "true",
        "GEMINI_TELEMETRY_ENABLED": "false",
        "NO_COLOR": "1",
    }


async def test_model_choice(stub: StubCli) -> None:
    stub.set(stdout=gemini_success(GOOD))

    await engine_for(stub).translate(REQUEST.model_copy(update={"model": "flash"}))
    await engine_for(stub, default_model="pro").translate(REQUEST)

    first, second = (call["argv"] for call in stub.calls())
    assert first[first.index("--model") + 1] == "flash"
    assert second[second.index("--model") + 1] == "pro"


async def test_tool_events_and_warnings_do_not_matter(stub: StubCli) -> None:
    lines = gemini_success(GOOD)
    extra = [
        event(type="tool_use", tool_name="read_file", tool_id="t1", parameters={"path": "x"}),
        event(
            type="tool_result", tool_id="t1", status="error", error={"type": "x", "message": "no"}
        ),
        event(type="error", severity="warning", message="Loop detected, stopping"),
        event(type="error", severity="error", message="non-fatal glitch"),
    ]
    stub.set(stdout=[*lines[:2], *extra, *lines[2:]])

    result = await engine_for(stub).translate(REQUEST)

    assert result.translations["b1"] == "Bonne ⟦1⟧nuit⟦/1⟧."


async def test_usage_without_the_input_breakdown(stub: StubCli) -> None:
    stats = {"input_tokens": 500, "output_tokens": 50, "cached": 100}
    stub.set(stdout=gemini_success(GOOD, stats=stats))

    result = await engine_for(stub).translate(REQUEST)

    assert result.usage == Usage(input_tokens=400, output_tokens=50, cache_read_tokens=100)


async def test_no_stats_means_no_usage_and_no_model(stub: StubCli) -> None:
    lines = [line for line in gemini_success(GOOD) if '"init"' not in line]
    lines[-1] = event(type="result", status="success")
    stub.set(stdout=lines)

    result = await engine_for(stub).translate(REQUEST)

    assert result.usage is None
    assert result.model is None


async def test_success_without_text_is_no_output(stub: StubCli) -> None:
    stub.set(stdout=gemini_success(" "))

    with pytest.raises(InvalidOutput) as info:
        await engine_for(stub).translate(REQUEST)
    assert info.value.reason is InvalidOutputReason.NO_OUTPUT


async def test_complete_json(stub: StubCli) -> None:
    class Answer(BaseModel):
        style: str

    stub.set(stdout=gemini_success('{"style": "formal"}'))

    answer = await engine_for(stub).complete_json("SYS", "Describe.", Answer)

    assert answer == Answer(style="formal")
    call = stub.calls()[0]
    assert call["stdin"] == "Describe."
    assert call["files"]["system.md"] == "SYS"


# ---------------------------------------------------------------- errors


async def test_missing_auth_is_auth_required(stub: StubCli) -> None:
    stub.set(stderr=GEMINI_AUTH_STDERR, exit=41)

    with pytest.raises(AuthRequired) as info:
        await engine_for(stub).translate(REQUEST)
    assert info.value.hint == AUTH_HINT


async def test_auth_exit_status_alone_is_auth_required(stub: StubCli) -> None:
    stub.set(stderr="something unexpected\n", exit=41)

    with pytest.raises(AuthRequired):
        await engine_for(stub).translate(REQUEST)


async def test_quota_is_rate_limited(stub: StubCli) -> None:
    stub.set(stdout_file=recorded("gemini/quota_exhausted.jsonl"), exit=1)

    with pytest.raises(RateLimited) as info:
        await engine_for(stub).translate(REQUEST)
    assert info.value.retry_after == pytest.approx(30)


async def test_api_429_with_retry_delay(stub: StubCli) -> None:
    message = "[API Error: 429 RESOURCE_EXHAUSTED. Please retry in 12.5s.]"
    stub.set(stdout=[event(type="result", status="error", error={"type": "e", "message": message})])

    with pytest.raises(RateLimited) as info:
        await engine_for(stub).translate(REQUEST)
    assert info.value.retry_after == pytest.approx(12.5)


async def test_overloaded_is_unavailable(stub: StubCli) -> None:
    stub.set(stdout_file=recorded("gemini/overloaded.jsonl"), exit=1)

    with pytest.raises(EngineUnavailable, match="503"):
        await engine_for(stub).translate(REQUEST)


async def test_unknown_model_is_an_engine_error(stub: StubCli) -> None:
    message = "[API Error: models/gemini-9 is not found for API version v1beta]"
    stub.set(stdout=[event(type="result", status="error", error={"type": "e", "message": message})])

    with pytest.raises(EngineError, match="cannot use this model") as info:
        await engine_for(stub).translate(REQUEST)
    assert type(info.value) is EngineError


async def test_other_reported_errors_are_engine_errors(stub: StubCli) -> None:
    stub.set(stdout=[event(type="result", status="error", error={"type": "e"})], exit=1)

    with pytest.raises(EngineError, match="reported an error") as info:
        await engine_for(stub).translate(REQUEST)
    assert type(info.value) is EngineError


async def test_crash_without_result_is_unavailable(stub: StubCli) -> None:
    stub.set(stdout=gemini_success(GOOD)[:2], stderr="FATAL ERROR: heap out of memory\n", exit=134)

    with pytest.raises(EngineUnavailable, match=r"exit code 134\): FATAL ERROR"):
        await engine_for(stub).translate(REQUEST)


async def test_not_on_path() -> None:
    with pytest.raises(EngineUnavailable, match="not found on PATH"):
        await GeminiCliEngine(which=lambda _: None).translate(REQUEST)


async def test_binary_that_cannot_start(tmp_path: Path) -> None:
    engine = GeminiCliEngine(which=lambda _: str(tmp_path / "gemini"))
    with pytest.raises(EngineUnavailable) as info:
        await engine.translate(REQUEST)
    assert INSTALL_HINT in info.value.message


def test_concurrency_must_be_positive() -> None:
    with pytest.raises(ValueError, match="concurrency"):
        GeminiCliEngine(concurrency=0)


# ---------------------------------------------------------------- health


async def test_health_probe_ok(stub: StubCli) -> None:
    stub.set(stdout=gemini_success("OK"))

    health = await engine_for(stub).health()

    assert health.status is HealthStatus.OK
    [call] = stub.calls()
    assert call["argv"][call["argv"].index("--model") + 1] == PROBE_MODEL


async def test_health_auth_required(stub: StubCli) -> None:
    stub.set(stderr=GEMINI_AUTH_STDERR, exit=41)

    health = await engine_for(stub).health()

    assert health.status is HealthStatus.AUTH_REQUIRED
    assert health.hint == AUTH_HINT


async def test_health_rate_limited_is_an_error(stub: StubCli) -> None:
    stub.set(stdout_file=recorded("gemini/quota_exhausted.jsonl"), exit=1)

    health = await engine_for(stub).health()

    assert health.status is HealthStatus.ERROR
    assert health.message == "Signed in, but a quota or rate limit is reached (retry in 30 s)."


async def test_health_rate_limited_without_delay(stub: StubCli) -> None:
    message = "Quota exceeded for quota metric 'Generate Content API requests per day'"
    stub.set(stdout=[event(type="result", status="error", error={"type": "e", "message": message})])

    health = await engine_for(stub).health()

    assert health.message == "Signed in, but a quota or rate limit is reached."


async def test_health_other_error(stub: StubCli) -> None:
    stub.set(stdout_file=recorded("gemini/overloaded.jsonl"), exit=1)

    health = await engine_for(stub).health()

    assert health.status is HealthStatus.ERROR
    assert health.message is not None
    assert "503" in health.message


async def test_health_not_installed() -> None:
    health = await GeminiCliEngine(which=lambda _: None).health()
    assert health.status is HealthStatus.NOT_INSTALLED
    assert health.hint == INSTALL_HINT


async def test_an_outdated_cli_is_unavailable_with_an_update_hint(stub: StubCli) -> None:
    stub.set(stderr="Unknown argument: allowed-mcp-server-names\n", exit=42)

    with pytest.raises(EngineUnavailable) as info:
        await engine_for(stub).translate(REQUEST)
    assert gemini_cli.UPDATE_HINT in info.value.message
