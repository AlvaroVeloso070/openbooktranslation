from __future__ import annotations

import asyncio
import os
from pathlib import Path

import pytest
from claude_agent_sdk import (
    AssistantMessage,
    CLIConnectionError,
    CLINotFoundError,
    ProcessError,
    ResultError,
    SystemMessage,
    TextBlock,
)
from pydantic import BaseModel

from openbooktranslation.engines import claude_subscription
from openbooktranslation.engines.base import BlockIn, HealthStatus, TranslationRequest, Usage
from openbooktranslation.engines.claude_subscription import (
    ISOLATION_ENV,
    ISOLATION_FLAGS,
    LOGIN_HINT,
    PROBE_MODEL,
    ClaudeSubscriptionEngine,
)
from openbooktranslation.engines.errors import (
    AuthRequired,
    EngineError,
    EngineUnavailable,
    InvalidOutput,
    InvalidOutputReason,
    RateLimited,
)
from tests.engine_mocks import (
    FakeQuery,
    assistant,
    rate_limit_event,
    result,
    success_messages,
    translations_json,
    which_found,
    which_missing,
)

REAL_DEFAULT_QUERY = claude_subscription._default_query  # pyright: ignore[reportPrivateUsage]
NOW = 1_800_000_000.0
REQ = TranslationRequest(
    system="You are a literary translator from English to Brazilian Portuguese.",
    model="claude-opus-5-5",
    effort="high",
    blocks=[BlockIn(id="0001-00001", text="Hello, ⟦1⟧world⟦/1⟧.")],
)
GOOD = translations_json({"0001-00001": "Olá, ⟦1⟧mundo⟦/1⟧."})


def make_engine(fake: FakeQuery, **kwargs: object) -> ClaudeSubscriptionEngine:
    return ClaudeSubscriptionEngine(
        query_fn=fake,
        which=which_found,
        clock=lambda: NOW,
        **kwargs,  # type: ignore[arg-type]
    )


# ---------------------------------------------------------------- options


async def test_options_isolate_the_call() -> None:
    fake = FakeQuery(success_messages(GOOD))
    await make_engine(fake).translate(REQ)

    prompt, options = fake.calls[0]
    assert options.tools == []  # no built-in tools
    assert options.allowed_tools == []
    assert options.permission_mode == "dontAsk"
    assert options.max_turns == 1  # a single turn
    assert options.system_prompt == REQ.system  # our system prompt, verbatim
    assert options.model == "claude-opus-5-5"
    assert options.effort == "high"
    assert options.setting_sources == []  # no user/project/local settings
    assert options.skills == []
    assert options.plugins == []
    assert options.mcp_servers == {}
    assert options.strict_mcp_config is True
    assert options.verbatim_prompts is True
    assert options.cli_path == "/usr/local/bin/claude"
    # the isolation switches, plus PATH with the tool's folder first (engines/locate.py)
    assert set(options.env) == {*ISOLATION_ENV, "PATH"}
    assert {name: options.env[name] for name in ISOLATION_ENV} == ISOLATION_ENV
    assert "/usr/local/bin" in options.env["PATH"].split(os.pathsep)
    assert options.extra_args == ISOLATION_FLAGS
    assert options.client_app is not None
    assert options.client_app.startswith("openbooktranslation/")
    assert "Claude Code" not in options.client_app
    assert '"0001-00001"' in prompt


async def test_cwd_is_an_isolated_temporary_directory() -> None:
    fake = FakeQuery(success_messages(GOOD))
    engine = make_engine(fake)
    await engine.translate(REQ)
    await engine.translate(REQ)

    first, second = (Path(str(options.cwd)) for _, options in fake.calls)
    assert fake.cwd_existed == [True, True]  # it existed during the call
    assert first != second  # a fresh one per call
    assert first.name.startswith("obt-claude-")
    _assert_isolated_and_removed(first, second)


def _assert_isolated_and_removed(*dirs: Path) -> None:
    for path in dirs:
        assert path.resolve() != Path(os.getcwd()).resolve()
        assert not path.exists()  # removed afterwards


async def test_isolation_env_only_disables_features() -> None:
    assert all(name.startswith("CLAUDE_CODE_DISABLE_") for name in ISOLATION_ENV)
    assert all(value == "1" for value in ISOLATION_ENV.values())


def test_default_query_delegates_to_the_sdk(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[tuple[str, object]] = []

    def recorder(*, prompt: str, options: object) -> str:
        seen.append((prompt, options))
        return "stream"

    monkeypatch.setattr(claude_subscription, "query", recorder)
    sentinel = object()
    assert REAL_DEFAULT_QUERY(prompt="p", options=sentinel) == "stream"  # type: ignore[arg-type,comparison-overlap]
    assert seen == [("p", sentinel)]


# ---------------------------------------------------------------- results


async def test_translate_success_with_usage() -> None:
    fake = FakeQuery(success_messages(GOOD))
    res = await make_engine(fake).translate(REQ)
    assert res.translations == {"0001-00001": "Olá, ⟦1⟧mundo⟦/1⟧."}
    assert res.usage == Usage(
        input_tokens=120,
        output_tokens=45,
        cache_read_tokens=7,
        cache_write_tokens=3,
        cost_usd=0.0123,
    )
    assert res.model == "claude-opus-5-5"


async def test_usage_none_when_not_reported() -> None:
    final = result(GOOD, cost=None)
    final.usage = None
    fake = FakeQuery([assistant(GOOD), final])
    res = await make_engine(fake).translate(REQ)
    assert res.usage is None


async def test_falls_back_to_assistant_text_when_result_has_none() -> None:
    fake = FakeQuery([assistant(GOOD), result(None)])
    res = await make_engine(fake).translate(REQ)
    assert res.translations["0001-00001"] == "Olá, ⟦1⟧mundo⟦/1⟧."


async def test_ignores_subagent_text() -> None:
    sub = AssistantMessage(content=[TextBlock(text="noise")], model="x", parent_tool_use_id="t")
    fake = FakeQuery([sub, assistant(GOOD), result(None)])
    res = await make_engine(fake).translate(REQ)
    assert res.translations["0001-00001"] == "Olá, ⟦1⟧mundo⟦/1⟧."


async def test_other_messages_are_ignored() -> None:
    init = SystemMessage(subtype="init", data={"model": "claude-opus-5-5"})
    fake = FakeQuery([init, *success_messages(GOOD)])
    assert (await make_engine(fake).translate(REQ)).translations


async def test_fenced_output_is_accepted() -> None:
    fenced = f"```json\n{GOOD}\n```"
    res = await make_engine(FakeQuery(success_messages(fenced))).translate(REQ)
    assert res.translations["0001-00001"] == "Olá, ⟦1⟧mundo⟦/1⟧."


@pytest.mark.parametrize(
    ("text", "reason"),
    [
        ("I cannot do that.", InvalidOutputReason.NOT_JSON),
        (translations_json({}), InvalidOutputReason.MISSING_IDS),
        (translations_json({"0001-00001": "Olá, mundo."}), InvalidOutputReason.PLACEHOLDERS),
    ],
)
async def test_invalid_output(text: str, reason: InvalidOutputReason) -> None:
    with pytest.raises(InvalidOutput) as info:
        await make_engine(FakeQuery(success_messages(text))).translate(REQ)
    assert info.value.reason is reason


async def test_empty_output() -> None:
    with pytest.raises(InvalidOutput) as info:
        await make_engine(FakeQuery([result("  ")])).translate(REQ)
    assert info.value.reason is InvalidOutputReason.NO_OUTPUT


async def test_no_result_message_is_unavailable() -> None:
    with pytest.raises(EngineUnavailable, match="without a result"):
        await make_engine(FakeQuery([assistant(GOOD)])).translate(REQ)


async def test_complete_json() -> None:
    class Notes(BaseModel):
        notes: list[str]

    fake = FakeQuery(success_messages('{"notes": ["formal"]}'))
    parsed = await make_engine(fake, default_model="claude-sonnet-5-5").complete_json(
        "system", "user text", Notes
    )
    assert parsed == Notes(notes=["formal"])
    prompt, options = fake.calls[0]
    assert prompt == "user text"
    assert options.model == "claude-sonnet-5-5"
    assert options.system_prompt == "system"


# ---------------------------------------------------------------- error mapping


async def test_rate_limit_event_gives_retry_after() -> None:
    fake = FakeQuery(
        [
            rate_limit_event(int(NOW) + 3600),
            assistant("Claude AI usage limit reached", error="rate_limit"),
            result("Claude AI usage limit reached", is_error=True),
        ]
    )
    with pytest.raises(RateLimited) as info:
        await make_engine(fake).translate(REQ)
    assert info.value.retry_after == 3600


async def test_rate_limit_reset_parsed_from_text() -> None:
    text = f"Claude AI usage limit reached|{int(NOW) + 90}"
    fake = FakeQuery([result(text, is_error=True)])
    with pytest.raises(RateLimited) as info:
        await make_engine(fake).translate(REQ)
    assert info.value.retry_after == 90


async def test_rate_limit_from_status_without_reset_time() -> None:
    fake = FakeQuery([result("API Error: overloaded?", is_error=True, api_error_status=429)])
    with pytest.raises(RateLimited) as info:
        await make_engine(fake).translate(REQ)
    assert info.value.retry_after is None


async def test_allowed_rate_limit_event_is_not_an_error() -> None:
    fake = FakeQuery(
        [rate_limit_event(int(NOW) + 60, status="allowed_warning"), *success_messages(GOOD)]
    )
    res = await make_engine(fake).translate(REQ)
    assert res.translations


async def test_past_reset_time_gives_zero() -> None:
    fake = FakeQuery([rate_limit_event(int(NOW) - 10), result("limit", is_error=True)])
    with pytest.raises(RateLimited) as info:
        await make_engine(fake).translate(REQ)
    assert info.value.retry_after == 0


@pytest.mark.parametrize(
    "messages",
    [
        [
            assistant("Invalid API key · Please run /login", error="authentication_failed"),
            result("Invalid API key · Please run /login", is_error=True),
        ],
        [result("API Error", is_error=True, api_error_status=401)],
        [result("OAuth token has expired. Please run /login", is_error=True)],
    ],
)
async def test_auth_errors(messages: list[object]) -> None:
    with pytest.raises(AuthRequired) as info:
        await make_engine(FakeQuery(messages)).translate(REQ)  # type: ignore[arg-type]
    assert info.value.hint == LOGIN_HINT


@pytest.mark.parametrize(
    "messages",
    [
        [assistant("API Error: 529", error="server_error"), result("API Error", is_error=True)],
        [result("API Error: Overloaded", is_error=True, api_error_status=529)],
    ],
)
async def test_server_errors_are_unavailable(messages: list[object]) -> None:
    with pytest.raises(EngineUnavailable):
        await make_engine(FakeQuery(messages)).translate(REQ)  # type: ignore[arg-type]


async def test_max_turns_is_invalid_output() -> None:
    fake = FakeQuery([result(None, is_error=True, subtype="error_max_turns")])
    with pytest.raises(InvalidOutput) as info:
        await make_engine(fake).translate(REQ)
    assert info.value.reason is InvalidOutputReason.NO_OUTPUT


async def test_other_errors_are_engine_errors() -> None:
    fake = FakeQuery([result("API Error: prompt too long", is_error=True, api_error_status=400)])
    with pytest.raises(EngineError) as info:
        await make_engine(fake).translate(REQ)
    assert type(info.value) is EngineError
    assert "prompt too long" in info.value.message


async def test_billing_error_is_engine_error() -> None:
    fake = FakeQuery(
        [
            assistant("Credit balance too low", error="billing_error"),
            result("x", is_error=True, errors=["billing"]),
        ]
    )
    with pytest.raises(EngineError) as info:
        await make_engine(fake).translate(REQ)
    assert type(info.value) is EngineError


async def test_result_error_exception_is_mapped() -> None:
    error = ResultError(
        "failed",
        data={"subtype": "success", "result": "API Error", "api_error_status": 429},
        exit_code=1,
    )
    with pytest.raises(RateLimited) as info:
        await make_engine(FakeQuery(error=error)).translate(REQ)
    assert isinstance(info.value.__cause__, ResultError)


async def test_cli_not_found_is_unavailable() -> None:
    with pytest.raises(EngineUnavailable, match="could not be started"):
        await make_engine(FakeQuery(error=CLINotFoundError())).translate(REQ)


async def test_process_error_is_unavailable() -> None:
    error = ProcessError("crashed", exit_code=137, stderr="Killed")
    with pytest.raises(EngineUnavailable, match="137"):
        await make_engine(FakeQuery(error=error)).translate(REQ)


async def test_process_error_with_login_message_is_auth() -> None:
    error = ProcessError("failed", exit_code=1, stderr="Not logged in · Please run /login")
    with pytest.raises(AuthRequired):
        await make_engine(FakeQuery(error=error)).translate(REQ)


async def test_process_error_after_rate_limit_event_is_rate_limited() -> None:
    error = ProcessError("failed", exit_code=1, stderr="")
    fake = FakeQuery([rate_limit_event(int(NOW) + 5)], error=error)
    with pytest.raises(RateLimited) as info:
        await make_engine(fake).translate(REQ)
    assert info.value.retry_after == 5


async def test_connection_error_is_unavailable() -> None:
    with pytest.raises(EngineUnavailable, match="CLIConnectionError"):
        await make_engine(FakeQuery(error=CLIConnectionError("boom"))).translate(REQ)


async def test_translate_without_cli_is_unavailable() -> None:
    fake = FakeQuery(success_messages(GOOD))
    engine = ClaudeSubscriptionEngine(query_fn=fake, which=which_missing)
    with pytest.raises(EngineUnavailable, match="PATH"):
        await engine.translate(REQ)
    assert fake.calls == []


# ---------------------------------------------------------------- health


async def test_health_not_installed() -> None:
    fake = FakeQuery(success_messages("OK"))
    health = await ClaudeSubscriptionEngine(query_fn=fake, which=which_missing).health()
    assert health.status is HealthStatus.NOT_INSTALLED
    assert health.hint is not None
    assert "PATH" in health.hint
    assert fake.calls == []  # no probe when not installed


async def test_health_auth_required() -> None:
    fake = FakeQuery(
        [
            assistant("Please run /login", error="authentication_failed"),
            result("Please run /login", is_error=True),
        ]
    )
    health = await make_engine(fake).health()
    assert health.status is HealthStatus.AUTH_REQUIRED
    assert health.hint is not None
    assert "/login" in health.hint


async def test_health_ok_uses_a_cheap_probe() -> None:
    fake = FakeQuery(success_messages("OK"))
    health = await make_engine(fake).health()
    assert health.status is HealthStatus.OK
    options = fake.options
    assert options.model == PROBE_MODEL
    assert options.effort == "low"
    assert options.tools == []
    assert options.max_turns == 1


async def test_health_rate_limited_is_error_with_reset() -> None:
    fake = FakeQuery([rate_limit_event(int(NOW) + 60), result("limit", is_error=True)])
    health = await make_engine(fake).health()
    assert health.status is HealthStatus.ERROR
    assert health.message is not None
    assert "60" in health.message


async def test_health_rate_limited_without_reset() -> None:
    fake = FakeQuery([result("usage limit reached", is_error=True)])
    health = await make_engine(fake).health()
    assert health.status is HealthStatus.ERROR
    assert health.message == "Signed in, but the usage limit is reached."


async def test_health_other_error() -> None:
    health = await make_engine(FakeQuery(error=CLIConnectionError("x"))).health()
    assert health.status is HealthStatus.ERROR


# ---------------------------------------------------------------- concurrency, cancellation


def test_concurrency_must_be_positive() -> None:
    with pytest.raises(ValueError, match="concurrency"):
        ClaudeSubscriptionEngine(concurrency=0)


@pytest.mark.parametrize("limit", [1, 2])
async def test_semaphore_bounds_concurrency(limit: int) -> None:
    gate = asyncio.Event()
    fake = FakeQuery(success_messages(GOOD), gate=gate)
    engine = make_engine(fake, concurrency=limit)
    tasks = [asyncio.create_task(engine.translate(REQ)) for _ in range(5)]
    await fake.started.wait()
    for _ in range(10):
        await asyncio.sleep(0)
    assert fake.active == limit
    gate.set()
    results = await asyncio.gather(*tasks)
    assert len(results) == 5
    assert fake.max_active == limit


def test_default_concurrency_is_one() -> None:
    assert ClaudeSubscriptionEngine().concurrency == 1


async def test_cancellation_terminates_the_process() -> None:
    fake = FakeQuery(hang=True, spawn=True)
    task = asyncio.create_task(make_engine(fake).translate(REQ))
    await fake.started.wait()
    process = fake.processes[0]
    assert process.returncode is None
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert process.returncode is not None  # the child is gone: no orphan
    assert fake.closed == 1
    assert fake.active == 0


async def test_stream_is_closed_on_error() -> None:
    fake = FakeQuery([result("x", is_error=True, api_error_status=500)])
    with pytest.raises(EngineUnavailable):
        await make_engine(fake).translate(REQ)
    assert fake.closed == 1


async def test_plain_iterator_without_aclose_is_supported() -> None:
    class PlainIterator:
        def __init__(self) -> None:
            self._items = iter(success_messages(GOOD))

        def __aiter__(self) -> PlainIterator:
            return self

        async def __anext__(self) -> object:
            try:
                return next(self._items)
            except StopIteration:
                raise StopAsyncIteration from None

    engine = ClaudeSubscriptionEngine(
        query_fn=lambda **_: PlainIterator(),  # type: ignore[arg-type,return-value]
        which=which_found,
    )
    assert (await engine.translate(REQ)).translations
