from __future__ import annotations

import asyncio
from typing import Any, cast

import anthropic
import pytest
from pydantic import BaseModel

from openbooktranslation.engines import anthropic_api, credentials
from openbooktranslation.engines.anthropic_api import (
    AUTH_HINT,
    FALLBACK_BETA,
    AnthropicApiEngine,
)
from openbooktranslation.engines.base import (
    TRANSLATION_OUTPUT_SCHEMA,
    BlockIn,
    HealthStatus,
    TranslationRequest,
    Usage,
)
from openbooktranslation.engines.errors import (
    AuthRequired,
    ContentRefused,
    EngineError,
    EngineUnavailable,
    InvalidOutput,
    InvalidOutputReason,
    RateLimited,
)
from tests.engine_mocks import (
    FakeAnthropicClient,
    api_status_error,
    beta_message,
    connection_error,
    translations_json,
)

REAL_DEFAULT_CLIENT = anthropic_api._default_client  # pyright: ignore[reportPrivateUsage]
NOW = 1_800_000_000.0  # 2027-01-15 08:00:00 UTC
REQ = TranslationRequest(
    system="You are a literary translator. Glossary: Shire → Condado.",
    model="claude-opus-5-5",
    effort="medium",
    blocks=[BlockIn(id="0001-00001", text="Hello, ⟦1⟧world⟦/1⟧.")],
)
GOOD = translations_json({"0001-00001": "Olá, ⟦1⟧mundo⟦/1⟧."})


def make_engine(client: FakeAnthropicClient, **kwargs: Any) -> AnthropicApiEngine:
    return AnthropicApiEngine(
        client_factory=lambda: cast(anthropic.AsyncAnthropic, client),
        clock=lambda: NOW,
        **kwargs,
    )


# ---------------------------------------------------------------- client construction


def test_default_client_is_built_with_zero_arguments(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[tuple[tuple[Any, ...], dict[str, Any]]] = []

    def recorder(*args: Any, **kwargs: Any) -> FakeAnthropicClient:
        seen.append((args, kwargs))
        return FakeAnthropicClient()

    monkeypatch.setattr(anthropic, "AsyncAnthropic", recorder)
    REAL_DEFAULT_CLIENT()
    assert seen == [((), {})]  # the SDK's own credential resolution applies


def test_engine_uses_default_client_factory() -> None:
    engine = AnthropicApiEngine()
    assert engine._client_factory is anthropic_api._default_client  # pyright: ignore[reportPrivateUsage]


async def test_client_is_created_lazily_once() -> None:
    created: list[FakeAnthropicClient] = []

    def factory() -> anthropic.AsyncAnthropic:
        client = FakeAnthropicClient([beta_message(GOOD)])
        created.append(client)
        return cast(anthropic.AsyncAnthropic, client)

    engine = AnthropicApiEngine(client_factory=factory)
    assert created == []
    await engine.translate(REQ)
    await engine.translate(REQ)
    assert len(created) == 1


async def test_missing_credentials_at_construction_is_auth_required() -> None:
    def factory() -> anthropic.AsyncAnthropic:
        raise anthropic.CredentialsError("no credentials")

    with pytest.raises(AuthRequired) as info:
        await AnthropicApiEngine(client_factory=factory).translate(REQ)
    assert info.value.hint == AUTH_HINT
    assert info.value.__cause__ is None


# ---------------------------------------------------------------- credentials (E12, ADR 0010)

STORED_KEY = "sk-ant-test-0000000000000000-WXYZ"


def test_default_client_passes_a_keychain_key(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[dict[str, Any]] = []

    def recorder(**kwargs: Any) -> FakeAnthropicClient:
        seen.append(kwargs)
        return FakeAnthropicClient()

    monkeypatch.setattr(anthropic, "AsyncAnthropic", recorder)
    REAL_DEFAULT_CLIENT(api_key=STORED_KEY)
    assert seen == [{"api_key": STORED_KEY}]


class _RecordingFactory:
    def __init__(self) -> None:
        self.calls: list[dict[str, Any]] = []

    def __call__(self, **kwargs: Any) -> anthropic.AsyncAnthropic:
        self.calls.append(kwargs)
        return cast(anthropic.AsyncAnthropic, FakeAnthropicClient([beta_message(GOOD)] * 3))


async def test_the_environment_wins_over_the_keychain(monkeypatch: pytest.MonkeyPatch) -> None:
    credentials.save_api_key("anthropic-api", STORED_KEY)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "from-the-environment")
    factory = _RecordingFactory()
    await AnthropicApiEngine(client_factory=factory).translate(REQ)
    assert factory.calls == [{}]  # the SDK reads the variable itself


async def test_a_keychain_key_is_passed_to_the_sdk(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    credentials.save_api_key("anthropic-api", STORED_KEY)
    factory = _RecordingFactory()
    await AnthropicApiEngine(client_factory=factory).translate(REQ)
    assert factory.calls == [{"api_key": STORED_KEY}]


async def test_without_any_key_the_sdk_resolves_its_own(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    factory = _RecordingFactory()
    await AnthropicApiEngine(client_factory=factory).translate(REQ)
    assert factory.calls == [{}]


async def test_saving_or_removing_a_key_rebuilds_the_client(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    factory = _RecordingFactory()
    engine = AnthropicApiEngine(client_factory=factory)
    await engine.translate(REQ)
    credentials.save_api_key("anthropic-api", STORED_KEY)
    await engine.translate(REQ)
    await engine.translate(REQ)  # no change: the client is reused
    credentials.delete_api_key("anthropic-api")
    await engine.translate(REQ)
    assert factory.calls == [{}, {"api_key": STORED_KEY}, {}]


# ---------------------------------------------------------------- request shape


async def test_request_has_cached_system_model_schema_and_effort() -> None:
    client = FakeAnthropicClient([beta_message(GOOD)])
    await make_engine(client).translate(REQ)

    params = client.messages_api.calls[0]
    assert params["model"] == "claude-opus-5-5"
    assert params["system"] == [
        {"type": "text", "text": REQ.system, "cache_control": {"type": "ephemeral"}}
    ]
    assert params["output_config"] == {
        "format": {"type": "json_schema", "schema": TRANSLATION_OUTPUT_SCHEMA},
        "effort": "medium",
    }
    assert params["max_tokens"] == 64_000
    assert params["messages"][0]["role"] == "user"
    assert '"0001-00001"' in params["messages"][0]["content"]
    assert params["betas"] == [FALLBACK_BETA]
    assert params["fallbacks"] == "default"
    assert "thinking" not in params  # adaptive by default; never disabled


async def test_no_effort_no_fallback_for_unsupported_model() -> None:
    client = FakeAnthropicClient([beta_message(GOOD, model="claude-haiku-5-5")])
    req = REQ.model_copy(update={"model": "claude-haiku-5-5", "effort": None})
    await make_engine(client).translate(req)
    params = client.messages_api.calls[0]
    assert "effort" not in params["output_config"]
    assert "betas" not in params
    assert "fallbacks" not in params


async def test_fallback_can_be_disabled() -> None:
    client = FakeAnthropicClient([beta_message(GOOD)])
    await make_engine(client, refusal_fallback=False).translate(REQ)
    assert "fallbacks" not in client.messages_api.calls[0]


def test_default_model() -> None:
    assert AnthropicApiEngine().default_model == "claude-opus-5-5"


# ---------------------------------------------------------------- results


async def test_translate_success_and_usage_mapping() -> None:
    client = FakeAnthropicClient([beta_message(GOOD)])
    res = await make_engine(client).translate(REQ)
    assert res.translations == {"0001-00001": "Olá, ⟦1⟧mundo⟦/1⟧."}
    assert res.usage == Usage(
        input_tokens=200, output_tokens=50, cache_read_tokens=150, cache_write_tokens=20
    )
    assert res.model == "claude-opus-5-5"
    assert client.messages_api.open_streams == 0


async def test_usage_without_cache_fields() -> None:
    message = beta_message(GOOD, usage={"input_tokens": 5, "output_tokens": 6})
    res = await make_engine(FakeAnthropicClient([message])).translate(REQ)
    assert res.usage == Usage(input_tokens=5, output_tokens=6)


async def test_served_by_fallback_model_is_reported() -> None:
    client = FakeAnthropicClient([beta_message(GOOD, model="claude-opus-4-8")])
    res = await make_engine(client).translate(REQ)
    assert res.model == "claude-opus-4-8"


async def test_refusal_raises_with_category() -> None:
    message = beta_message(
        "",
        stop_reason="refusal",
        stop_details={"type": "refusal", "category": "cyber", "explanation": "Declined."},
    )
    with pytest.raises(ContentRefused) as info:
        await make_engine(FakeAnthropicClient([message])).translate(REQ)
    assert info.value.category == "cyber"
    assert isinstance(info.value, EngineError)
    assert "Declined." in info.value.message


async def test_refusal_without_details() -> None:
    message = beta_message("", stop_reason="refusal")
    with pytest.raises(ContentRefused) as info:
        await make_engine(FakeAnthropicClient([message])).translate(REQ)
    assert info.value.category is None


async def test_max_tokens_is_truncated_output() -> None:
    message = beta_message('{"translations": [', stop_reason="max_tokens")
    with pytest.raises(InvalidOutput) as info:
        await make_engine(FakeAnthropicClient([message])).translate(REQ)
    assert info.value.reason is InvalidOutputReason.TRUNCATED


async def test_invalid_ids_are_rejected_even_with_structured_output() -> None:
    message = beta_message(translations_json({"0001-00001": "x", "extra": "y"}))
    with pytest.raises(InvalidOutput) as info:
        await make_engine(FakeAnthropicClient([message])).translate(REQ)
    assert info.value.reason is InvalidOutputReason.EXTRA_IDS


async def test_complete_json_uses_transformed_schema() -> None:
    class Glossary(BaseModel):
        terms: list[str]

    client = FakeAnthropicClient([beta_message('{"terms": ["Shire"]}')])
    parsed = await make_engine(client).complete_json("sys", "user", Glossary, effort="low")
    assert parsed == Glossary(terms=["Shire"])
    params = client.messages_api.calls[0]
    schema = params["output_config"]["format"]["schema"]
    assert schema["additionalProperties"] is False
    assert "terms" in schema["properties"]
    assert params["output_config"]["effort"] == "low"
    assert params["model"] == "claude-opus-5-5"


# ---------------------------------------------------------------- error mapping


@pytest.mark.parametrize(
    ("header", "expected"),
    [
        ("30", 30.0),
        ("0.5", 0.5),
        (None, None),
        ("garbage", None),
        ("Sat, 16 Jan 2027 08:00:00 GMT", 86_400.0),
    ],
)
async def test_rate_limit_maps_retry_after(header: str | None, expected: float | None) -> None:
    headers = {"retry-after": header} if header is not None else {}
    error = api_status_error(anthropic.RateLimitError, 429, headers=headers, message="slow down")
    with pytest.raises(RateLimited) as info:
        await make_engine(FakeAnthropicClient([error])).translate(REQ)
    assert info.value.retry_after == expected
    assert "slow down" in info.value.message


async def test_retry_after_http_date_in_the_past() -> None:
    error = api_status_error(
        anthropic.RateLimitError, 429, headers={"retry-after": "Mon, 01 Jan 2001 00:00:00 GMT"}
    )
    with pytest.raises(RateLimited) as info:
        await make_engine(FakeAnthropicClient([error])).translate(REQ)
    assert info.value.retry_after == 0


@pytest.mark.parametrize(
    ("cls", "status"),
    [(anthropic.AuthenticationError, 401), (anthropic.PermissionDeniedError, 403)],
)
async def test_auth_errors(cls: type[anthropic.APIStatusError], status: int) -> None:
    error = api_status_error(cls, status)
    with pytest.raises(AuthRequired) as info:
        await make_engine(FakeAnthropicClient([error])).translate(REQ)
    assert info.value.hint == AUTH_HINT


async def test_credentials_error_at_request_time() -> None:
    error = anthropic.CredentialsError("no profile")
    with pytest.raises(AuthRequired):
        await make_engine(FakeAnthropicClient([error])).translate(REQ)


@pytest.mark.parametrize(
    "error",
    [
        api_status_error(anthropic.InternalServerError, 500),
        api_status_error(anthropic.OverloadedError, 529),
        connection_error(),
        anthropic.APITimeoutError(request=connection_error().request),
    ],
)
async def test_unavailable(error: Exception) -> None:
    with pytest.raises(EngineUnavailable):
        await make_engine(FakeAnthropicClient([error])).translate(REQ)


async def test_other_status_errors_are_engine_errors() -> None:
    error = api_status_error(anthropic.BadRequestError, 400, message="prompt is too long")
    with pytest.raises(EngineError) as info:
        await make_engine(FakeAnthropicClient([error])).translate(REQ)
    assert type(info.value) is EngineError
    assert "prompt is too long" in info.value.message


async def test_generic_sdk_error() -> None:
    with pytest.raises(EngineError, match="AnthropicError"):
        await make_engine(FakeAnthropicClient([anthropic.AnthropicError("weird")])).translate(REQ)


# ---------------------------------------------------------------- health


async def test_health_ok_uses_models_lookup() -> None:
    client = FakeAnthropicClient()
    health = await make_engine(client).health()
    assert health.status is HealthStatus.OK
    assert client.models.calls == ["claude-opus-5-5"]
    assert client.messages_api.calls == []  # no tokens spent


async def test_health_auth_required() -> None:
    client = FakeAnthropicClient(models_error=api_status_error(anthropic.AuthenticationError, 401))
    health = await make_engine(client).health()
    assert health.status is HealthStatus.AUTH_REQUIRED
    assert health.hint == AUTH_HINT


async def test_health_no_credentials() -> None:
    def factory() -> anthropic.AsyncAnthropic:
        raise anthropic.CredentialsError("none")

    health = await AnthropicApiEngine(client_factory=factory).health()
    assert health.status is HealthStatus.AUTH_REQUIRED


async def test_health_error() -> None:
    client = FakeAnthropicClient(models_error=connection_error())
    health = await make_engine(client).health()
    assert health.status is HealthStatus.ERROR


# ---------------------------------------------------------------- concurrency, cancellation


def test_concurrency_must_be_positive() -> None:
    with pytest.raises(ValueError, match="concurrency"):
        AnthropicApiEngine(concurrency=0)


async def test_cancellation_closes_the_stream() -> None:
    client = FakeAnthropicClient(hang=True)
    task = asyncio.create_task(make_engine(client).translate(REQ))
    await client.messages_api.started.wait()
    assert client.messages_api.open_streams == 1
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert client.messages_api.open_streams == 0
