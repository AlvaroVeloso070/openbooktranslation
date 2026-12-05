"""``codex-cli``: argument lockdown, event parsing, error mapping and health, against a stub
``codex`` executable (never the real CLI)."""

from __future__ import annotations

import json
import os
from pathlib import Path

import pytest
from pydantic import BaseModel

from openbooktranslation.engines import codex_cli
from openbooktranslation.engines.base import (
    TRANSLATION_OUTPUT_SCHEMA,
    BlockIn,
    HealthStatus,
    TranslationRequest,
    Usage,
)
from openbooktranslation.engines.codex_cli import (
    CONFIG_OVERRIDES,
    INSTALL_HINT,
    LOGIN_HINT,
    CodexCliEngine,
    build_exec_args,
    build_prompt,
)
from openbooktranslation.engines.errors import (
    AuthRequired,
    EngineError,
    EngineUnavailable,
    InvalidOutput,
    InvalidOutputReason,
    RateLimited,
)
from tests.helpers.cli_events import CODEX_LOGGED_IN, CODEX_NOT_LOGGED_IN, codex_success
from tests.helpers.stub_cli import StubCli, recorded

SYSTEM = "Translate from English to German."
REQUEST = TranslationRequest(
    system=SYSTEM,
    model="claude-opus-5-5",
    blocks=[BlockIn(id="b1", text="Hello ⟦1⟧world⟦/1⟧.")],
)
GOOD = json.dumps({"translations": [{"id": "b1", "text": "Hallo ⟦1⟧Welt⟦/1⟧."}]})


@pytest.fixture
def stub(tmp_path: Path) -> StubCli:
    stub = StubCli("codex", root=tmp_path)
    stub.record_env = ["NO_COLOR", "OBT_MARKER"]
    return stub.set()


def engine_for(stub: StubCli, **kwargs: object) -> CodexCliEngine:
    return CodexCliEngine(which=stub.which, **kwargs)  # type: ignore[arg-type]


def exec_with(stub: StubCli, **response: object) -> None:
    stub.set({"exec": dict(response), "login": {"stdout": [CODEX_LOGGED_IN]}})


# ---------------------------------------------------------------- command line


def test_exec_args_lock_the_run_down() -> None:
    args = build_exec_args(
        executable="/bin/codex", workdir="/work/w", model=None, effort=None, output_schema=None
    )
    assert args[:4] == ["/bin/codex", "exec", "--json", "--color"]
    joined = " ".join(args)
    for flag in (
        "--sandbox read-only",
        "--skip-git-repo-check",
        "--ephemeral",
        "--ignore-user-config",
        "--ignore-rules",
        "--cd /work/w",
    ):
        assert flag in joined
    for override in CONFIG_OVERRIDES:
        assert args[args.index(override) - 1] == "-c"
    assert 'web_search="disabled"' in CONFIG_OVERRIDES
    assert "--model" not in args
    assert "--output-schema" not in args
    assert not any(a.startswith("--dangerously") or a in ("--yolo", "--full-auto") for a in args)
    assert args[-1] == "-"  # prompt from stdin


def test_exec_args_with_model_effort_and_schema() -> None:
    args = build_exec_args(
        executable="codex", workdir="/w", model="gpt-5.5", effort="high", output_schema="/w/s.json"
    )
    assert args[args.index("--model") + 1] == "gpt-5.5"
    assert args[args.index("--output-schema") + 1] == "/w/s.json"
    assert 'model_reasoning_effort="high"' in args
    assert args[-1] == "-"


def test_prompt_puts_our_instructions_first() -> None:
    assert build_prompt("SYS", "USER") == "<instructions>\nSYS\n</instructions>\n\nUSER"


# ---------------------------------------------------------------- translate


async def test_translate_runs_an_isolated_exec(stub: StubCli, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("OBT_MARKER", "inherited")
    exec_with(stub, stdout=codex_success(GOOD))

    result = await engine_for(stub).translate(REQUEST)

    assert result.translations == {"b1": "Hallo ⟦1⟧Welt⟦/1⟧."}
    assert result.usage == Usage(
        input_tokens=2412 - 1024, output_tokens=187, cache_read_tokens=1024
    )
    assert result.model is None  # the Codex default served it
    [call] = stub.calls()
    argv = call["argv"]
    assert argv[0] == "exec"
    assert "--model" not in argv  # a Claude model id is not sent to Codex
    workdir = argv[argv.index("--cd") + 1]
    # the child reports its real cwd: on macOS /var/folders/... is /private/var/folders/...
    assert Path(call["cwd"]).resolve() == Path(workdir).resolve()
    assert Path(workdir).name.startswith("obt-codex-")
    assert not Path(workdir).exists()  # removed after the call
    assert call["files"] == {"output-schema.json": json.dumps(TRANSLATION_OUTPUT_SCHEMA)}
    assert argv[argv.index("--output-schema") + 1] == str(Path(workdir) / "output-schema.json")
    assert call["stdin"].startswith(f"<instructions>\n{SYSTEM}\n</instructions>")
    assert '"id": "b1"' in call["stdin"]
    assert call["env"] == {"NO_COLOR": "1", "OBT_MARKER": "inherited"}


async def test_translate_passes_model_and_effort(stub: StubCli) -> None:
    exec_with(stub, stdout=codex_success(GOOD))
    request = REQUEST.model_copy(update={"model": "gpt-5.5", "effort": "low"})

    result = await engine_for(stub).translate(request)

    argv = stub.calls()[0]["argv"]
    assert argv[argv.index("--model") + 1] == "gpt-5.5"
    assert 'model_reasoning_effort="low"' in argv
    assert result.model == "gpt-5.5"


async def test_default_model_replaces_a_claude_model(stub: StubCli) -> None:
    exec_with(stub, stdout=codex_success(GOOD))

    await engine_for(stub, default_model="gpt-5.5-mini").translate(REQUEST)

    argv = stub.calls()[0]["argv"]
    assert argv[argv.index("--model") + 1] == "gpt-5.5-mini"


async def test_explicit_env_replaces_ours(stub: StubCli) -> None:
    exec_with(stub, stdout=codex_success(GOOD))
    env = {"PATH": os.environ.get("PATH", "")}

    await engine_for(stub, env=env).translate(REQUEST)

    assert stub.calls()[0]["env"] == {"NO_COLOR": "1", "OBT_MARKER": None}


async def test_reconnect_errors_do_not_fail_a_completed_turn(stub: StubCli) -> None:
    lines = codex_success(GOOD)
    noise = json.dumps({"type": "error", "message": "Reconnecting... 1/5 (stream disconnected)"})
    exec_with(stub, stdout=[*lines[:2], noise, *lines[2:]])

    result = await engine_for(stub).translate(REQUEST)

    assert result.translations["b1"] == "Hallo ⟦1⟧Welt⟦/1⟧."


async def test_last_agent_message_wins(stub: StubCli) -> None:
    lines = codex_success(GOOD)
    early = json.dumps(
        {"type": "item.completed", "item": {"id": "x", "type": "agent_message", "text": "draft"}}
    )
    exec_with(stub, stdout=[*lines[:2], early, *lines[2:]])

    result = await engine_for(stub).translate(REQUEST)

    assert result.translations["b1"] == "Hallo ⟦1⟧Welt⟦/1⟧."


async def test_completed_turn_without_text_is_no_output(stub: StubCli) -> None:
    lines = [line for line in codex_success(GOOD) if "agent_message" not in line]
    exec_with(stub, stdout=lines)

    with pytest.raises(InvalidOutput) as info:
        await engine_for(stub).translate(REQUEST)
    assert info.value.reason is InvalidOutputReason.NO_OUTPUT


async def test_blank_message_is_no_output(stub: StubCli) -> None:
    exec_with(stub, stdout=codex_success("  "))

    with pytest.raises(InvalidOutput) as info:
        await engine_for(stub).translate(REQUEST)
    assert info.value.reason is InvalidOutputReason.NO_OUTPUT


async def test_usage_missing_is_none(stub: StubCli) -> None:
    lines = codex_success(GOOD)
    lines[-1] = json.dumps({"type": "turn.completed"})
    exec_with(stub, stdout=lines)

    result = await engine_for(stub).translate(REQUEST)

    assert result.usage is None


async def test_complete_json_has_no_output_schema(stub: StubCli) -> None:
    class Answer(BaseModel):
        terms: list[str]
        note: str | None = None

    exec_with(stub, stdout=codex_success('{"terms": ["Hobbit"]}'))

    answer = await engine_for(stub).complete_json("SYS", "Find terms.", Answer, effort="medium")

    assert answer == Answer(terms=["Hobbit"])
    call = stub.calls()[0]
    assert "--output-schema" not in call["argv"]
    assert call["files"] == {}
    assert call["stdin"] == build_prompt("SYS", "Find terms.")


# ---------------------------------------------------------------- errors


async def test_usage_limit_with_retry_after(stub: StubCli) -> None:
    exec_with(stub, stdout_file=recorded("codex/usage_limit.jsonl"), exit=1)

    with pytest.raises(RateLimited) as info:
        await engine_for(stub).translate(REQUEST)
    assert info.value.retry_after == pytest.approx(30)
    assert "usage limit" in info.value.message


async def test_usage_limit_with_long_delay(stub: StubCli) -> None:
    message = "You've hit your usage limit. ... or try again in 2 hours 31 minutes."
    exec_with(stub, stdout=[json.dumps({"type": "turn.failed", "error": {"message": message}})])

    with pytest.raises(RateLimited) as info:
        await engine_for(stub).translate(REQUEST)
    assert info.value.retry_after == pytest.approx(2 * 3600 + 31 * 60)


async def test_usage_limit_with_absolute_time_has_no_retry_after(stub: StubCli) -> None:
    message = "You've hit your usage limit. Try again at Dec 5th, 2026 3:04 PM."
    exec_with(stub, stdout=[json.dumps({"type": "error", "message": message})], exit=1)

    with pytest.raises(RateLimited) as info:
        await engine_for(stub).translate(REQUEST)
    assert info.value.retry_after is None


async def test_unauthorized_is_auth_required(stub: StubCli) -> None:
    exec_with(stub, stdout_file=recorded("codex/unauthorized.jsonl"), exit=1)

    with pytest.raises(AuthRequired) as info:
        await engine_for(stub).translate(REQUEST)
    assert info.value.hint == LOGIN_HINT


async def test_stderr_login_message_is_auth_required(stub: StubCli) -> None:
    exec_with(stub, stderr="Error: Not logged in. Run `codex login`.\n", exit=1)

    with pytest.raises(AuthRequired):
        await engine_for(stub).translate(REQUEST)


async def test_stream_disconnected_is_unavailable(stub: StubCli) -> None:
    exec_with(stub, stdout_file=recorded("codex/stream_disconnected.jsonl"), exit=1)

    with pytest.raises(EngineUnavailable, match="stream disconnected"):
        await engine_for(stub).translate(REQUEST)


async def test_unsupported_model_is_an_engine_error(stub: StubCli) -> None:
    message = "The 'gpt-x' model is not supported when using Codex with a ChatGPT account."
    exec_with(stub, stdout=[json.dumps({"type": "turn.failed", "error": {"message": message}})])

    with pytest.raises(EngineError, match="cannot use this model") as info:
        await engine_for(stub).translate(REQUEST)
    assert type(info.value) is EngineError


async def test_other_reported_errors_are_engine_errors(stub: StubCli) -> None:
    exec_with(stub, stdout=[json.dumps({"type": "turn.failed", "error": {}})], exit=1)

    with pytest.raises(EngineError, match="turn failed") as info:
        await engine_for(stub).translate(REQUEST)
    assert type(info.value) is EngineError


async def test_crash_without_events_is_unavailable_with_stderr(stub: StubCli) -> None:
    exec_with(stub, stderr="thread 'main' panicked at core/src/lib.rs:12\n", exit=101)

    with pytest.raises(EngineUnavailable, match=r"exit code 101\): thread 'main' panicked"):
        await engine_for(stub).translate(REQUEST)


async def test_not_on_path(stub: StubCli) -> None:
    engine = CodexCliEngine(which=lambda _: None)
    with pytest.raises(EngineUnavailable, match="not found on PATH"):
        await engine.translate(REQUEST)
    assert stub.calls() == []


async def test_binary_that_cannot_start(tmp_path: Path) -> None:
    engine = CodexCliEngine(which=lambda _: str(tmp_path / "missing" / "codex"))
    with pytest.raises(EngineUnavailable) as info:
        await engine.translate(REQUEST)
    assert INSTALL_HINT in info.value.message


async def test_timeout_is_unavailable(stub: StubCli) -> None:
    exec_with(stub, hang=True)

    with pytest.raises(EngineUnavailable, match="did not finish"):
        await engine_for(stub, timeout=1.0).translate(REQUEST)
    assert stub.all_dead()


def test_concurrency_must_be_positive() -> None:
    with pytest.raises(ValueError, match="concurrency"):
        CodexCliEngine(concurrency=0)


# ---------------------------------------------------------------- health


async def test_health_uses_login_status_only(stub: StubCli) -> None:
    stub.set({"login": {"stdout": ["Logged in using an API key - sk-proj-***ABCDE"]}})

    health = await engine_for(stub).health()

    assert health.status is HealthStatus.OK
    assert health.message == "Signed in with the `codex` CLI."  # the status text is not echoed
    [call] = stub.calls()
    assert call["argv"] == ["login", "status"]


async def test_health_not_logged_in(stub: StubCli) -> None:
    stub.set({"login": {"stdout": [CODEX_NOT_LOGGED_IN], "exit": 1}})

    health = await engine_for(stub).health()

    assert health.status is HealthStatus.AUTH_REQUIRED
    assert health.hint == LOGIN_HINT


async def test_health_not_installed() -> None:
    health = await CodexCliEngine(which=lambda _: None).health()
    assert health.status is HealthStatus.NOT_INSTALLED
    assert health.hint == INSTALL_HINT


async def test_health_binary_cannot_start(tmp_path: Path) -> None:
    health = await CodexCliEngine(which=lambda _: str(tmp_path / "codex")).health()
    assert health.status is HealthStatus.NOT_INSTALLED


async def test_health_timeout(stub: StubCli, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(codex_cli, "STATUS_TIMEOUT_SECONDS", 1.0)
    stub.set({"login": {"hang": True}})

    health = await engine_for(stub).health()

    assert health.status is HealthStatus.ERROR
    assert health.message is not None
    assert "did not finish" in health.message


async def test_an_outdated_cli_is_unavailable_with_an_update_hint(stub: StubCli) -> None:
    exec_with(stub, stderr="error: unexpected argument '--ephemeral' found\n", exit=2)

    with pytest.raises(EngineUnavailable) as info:
        await engine_for(stub).translate(REQUEST)
    assert codex_cli.UPDATE_HINT in info.value.message
