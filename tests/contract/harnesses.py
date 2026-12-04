"""Engine factories for the contract suite.

Each factory builds an engine forced into a given :data:`Scenario`. Real engines get their
state from a mocked SDK; the fake engine gets it from its modes. Every harness also says how
to wait until a call is in flight and whether everything it started has been cleaned up
(no live subprocess, no open stream), for the cancellation contract.
"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any, Literal, cast

import anthropic
import httpx2

from openbooktranslation.engines.anthropic_api import AnthropicApiEngine
from openbooktranslation.engines.base import (
    BlockIn,
    Engine,
    EngineHealth,
    HealthStatus,
    TranslationRequest,
)
from openbooktranslation.engines.claude_subscription import ClaudeSubscriptionEngine
from openbooktranslation.engines.codex_cli import CodexCliEngine
from openbooktranslation.engines.errors import AuthRequired, EngineUnavailable, RateLimited
from openbooktranslation.engines.fake import FakeEngine
from openbooktranslation.engines.gemini_cli import GeminiCliEngine
from openbooktranslation.engines.ollama import OllamaEngine
from tests.engine_mocks import (
    FakeAnthropicClient,
    FakeQuery,
    api_status_error,
    assistant,
    beta_message,
    connection_error,
    rate_limit_event,
    result,
    success_messages,
    translations_json,
    which_found,
    which_missing,
)
from tests.helpers.cli_events import (
    CODEX_LOGGED_IN,
    CODEX_NOT_LOGGED_IN,
    GEMINI_AUTH_STDERR,
    codex_success,
    gemini_success,
)
from tests.helpers.ollama_mock import OllamaMock, chat_response, tags_response
from tests.helpers.stub_cli import StubCli, recorded

Scenario = Literal[
    "success",
    "rate_limited",
    "auth_required",
    "unavailable",
    "invalid_json",
    "missing_id",
    "broken_placeholder",
    "hang",
    "health_ok",
    "health_not_installed",
    "health_auth_required",
]

NOW = 1_800_000_000.0
RETRY_AFTER = 30.0

REQUEST = TranslationRequest(
    system="Translate from English to Brazilian Portuguese.",
    model="claude-opus-5-5",
    blocks=[
        BlockIn(id="0001-00001", text="He said ⟦1⟧never⟦/1⟧ to ⟦2⟧⟦3⟧1⟦/3⟧⟦/2⟧."),
        BlockIn(id="0001-00002", text="Line⟦4/⟧break"),
    ],
)
TRANSLATED = {
    "0001-00001": "Ele disse ⟦1⟧nunca⟦/1⟧ para ⟦2⟧⟦3⟧1⟦/3⟧⟦/2⟧.",
    "0001-00002": "Quebra⟦4/⟧de linha",
}
NOT_JSON = "Sorry, here is the translation: Ele disse nunca."
MISSING_ID = translations_json({"0001-00001": TRANSLATED["0001-00001"]})
BROKEN_PLACEHOLDER = translations_json({**TRANSLATED, "0001-00001": "Ele disse nunca."})


@dataclass
class Harness:
    engine: Engine
    in_flight: Callable[[], Awaitable[object]]
    """Waits until the underlying vendor call has started."""
    cleaned_up: Callable[[], bool]
    """True when nothing the engine started is left running or open."""


class EngineFactory:
    id: str
    supports_not_installed: bool = True

    def make(self, scenario: Scenario) -> Harness:
        raise NotImplementedError


class FakeFactory(EngineFactory):
    id = "fake"

    def make(self, scenario: Scenario) -> Harness:
        started = asyncio.Event()

        async def hang(_: float) -> None:
            started.set()
            await asyncio.Event().wait()

        engines: dict[Scenario, FakeEngine] = {
            "success": FakeEngine("scripted", script=[TRANSLATED]),
            "rate_limited": FakeEngine("fail", error=RateLimited(retry_after=RETRY_AFTER)),
            "auth_required": FakeEngine("fail", error=AuthRequired(hint="log in")),
            "unavailable": FakeEngine("fail", error=EngineUnavailable("down")),
            "invalid_json": FakeEngine("scripted", script=[NOT_JSON]),
            "missing_id": FakeEngine("scripted", script=[MISSING_ID]),
            "broken_placeholder": FakeEngine("scripted", script=[BROKEN_PLACEHOLDER]),
            "hang": FakeEngine(latency=1.0, sleep=hang),
            "health_ok": FakeEngine(),
            "health_not_installed": FakeEngine(
                health=EngineHealth(status=HealthStatus.NOT_INSTALLED, hint="install it")
            ),
            "health_auth_required": FakeEngine(
                health=EngineHealth(status=HealthStatus.AUTH_REQUIRED, hint="log in")
            ),
        }
        return Harness(engine=engines[scenario], in_flight=started.wait, cleaned_up=lambda: True)


class ClaudeSubscriptionFactory(EngineFactory):
    id = "claude-subscription"

    def make(self, scenario: Scenario) -> Harness:
        reset = int(NOW + RETRY_AFTER)
        queries: dict[Scenario, FakeQuery] = {
            "success": FakeQuery(success_messages(translations_json(TRANSLATED))),
            "rate_limited": FakeQuery(
                [
                    rate_limit_event(reset),
                    assistant("Claude AI usage limit reached", error="rate_limit"),
                    result(f"Claude AI usage limit reached|{reset}", is_error=True),
                ]
            ),
            "auth_required": FakeQuery(
                [
                    assistant("Invalid API key · Please run /login", error="authentication_failed"),
                    result("Invalid API key · Please run /login", is_error=True),
                ]
            ),
            "unavailable": FakeQuery(
                [result("API Error: 529 Overloaded", is_error=True, api_error_status=529)]
            ),
            "invalid_json": FakeQuery(success_messages(NOT_JSON)),
            "missing_id": FakeQuery(success_messages(MISSING_ID)),
            "broken_placeholder": FakeQuery(success_messages(BROKEN_PLACEHOLDER)),
            "hang": FakeQuery(hang=True, spawn=True),
            "health_ok": FakeQuery(success_messages("OK")),
            "health_not_installed": FakeQuery(),
            "health_auth_required": FakeQuery(
                [
                    assistant("Not logged in · Please run /login", error="authentication_failed"),
                    result("Not logged in · Please run /login", is_error=True),
                ]
            ),
        }
        fake = queries[scenario]
        engine = ClaudeSubscriptionEngine(
            query_fn=fake,
            which=which_missing if scenario == "health_not_installed" else which_found,
            clock=lambda: NOW,
        )

        def cleaned_up() -> bool:
            no_process = all(process.returncode is not None for process in fake.processes)
            return no_process and fake.active == 0

        return Harness(engine=engine, in_flight=fake.started.wait, cleaned_up=cleaned_up)


class AnthropicApiFactory(EngineFactory):
    id = "anthropic-api"
    supports_not_installed = False  # an SDK dependency, nothing to install separately

    def make(self, scenario: Scenario) -> Harness:
        retry_header = {"retry-after": str(int(RETRY_AFTER))}
        clients: dict[Scenario, FakeAnthropicClient] = {
            "success": FakeAnthropicClient([beta_message(translations_json(TRANSLATED))]),
            "rate_limited": FakeAnthropicClient(
                [api_status_error(anthropic.RateLimitError, 429, headers=retry_header)]
            ),
            "auth_required": FakeAnthropicClient(
                [api_status_error(anthropic.AuthenticationError, 401)]
            ),
            "unavailable": FakeAnthropicClient([connection_error()]),
            "invalid_json": FakeAnthropicClient([beta_message(NOT_JSON)]),
            "missing_id": FakeAnthropicClient([beta_message(MISSING_ID)]),
            "broken_placeholder": FakeAnthropicClient([beta_message(BROKEN_PLACEHOLDER)]),
            "hang": FakeAnthropicClient(hang=True),
            "health_ok": FakeAnthropicClient(),
            "health_not_installed": FakeAnthropicClient(),
            "health_auth_required": FakeAnthropicClient(
                models_error=api_status_error(anthropic.AuthenticationError, 401)
            ),
        }
        client = clients[scenario]
        engine = AnthropicApiEngine(
            client_factory=lambda: cast(anthropic.AsyncAnthropic, client), clock=lambda: NOW
        )
        return Harness(
            engine=engine,
            in_flight=client.messages_api.started.wait,
            cleaned_up=lambda: client.messages_api.open_streams == 0,
        )


def _stub_harness(stub: StubCli, engine: Engine) -> Harness:
    # The stub leader is reaped by run_cli; `all_dead` checks it (and any recorded child).
    return Harness(engine=engine, in_flight=stub.started, cleaned_up=stub.all_dead)


class CodexCliFactory(EngineFactory):
    id = "codex-cli"

    def make(self, scenario: Scenario) -> Harness:
        failed = {"exit": 1}
        execs: dict[Scenario, dict[str, Any]] = {
            "success": {"stdout": codex_success(translations_json(TRANSLATED))},
            "rate_limited": {"stdout_file": recorded("codex/usage_limit.jsonl"), **failed},
            "auth_required": {"stdout_file": recorded("codex/unauthorized.jsonl"), **failed},
            "unavailable": {"stdout_file": recorded("codex/stream_disconnected.jsonl"), **failed},
            "invalid_json": {"stdout": codex_success(NOT_JSON)},
            "missing_id": {"stdout": codex_success(MISSING_ID)},
            "broken_placeholder": {"stdout": codex_success(BROKEN_PLACEHOLDER)},
            "hang": {"stdout": codex_success("")[:2], "hang": True},
        }
        stub = StubCli("codex")
        login: dict[str, Any] = {"stdout": [CODEX_LOGGED_IN]}
        if scenario == "health_auth_required":
            login = {"stdout": [CODEX_NOT_LOGGED_IN], "exit": 1}
        stub.set({"exec": execs.get(scenario, {}), "login": login})
        which = (lambda _: None) if scenario == "health_not_installed" else stub.which
        return _stub_harness(stub, CodexCliEngine(which=which))


class GeminiCliFactory(EngineFactory):
    id = "gemini-cli"

    def make(self, scenario: Scenario) -> Harness:
        failed = {"exit": 1}
        auth = {"stderr": GEMINI_AUTH_STDERR, "exit": 41}
        responses: dict[Scenario, dict[str, Any]] = {
            "success": {"stdout": gemini_success(translations_json(TRANSLATED))},
            "rate_limited": {"stdout_file": recorded("gemini/quota_exhausted.jsonl"), **failed},
            "auth_required": auth,
            "unavailable": {"stdout_file": recorded("gemini/overloaded.jsonl"), **failed},
            "invalid_json": {"stdout": gemini_success(NOT_JSON)},
            "missing_id": {"stdout": gemini_success(MISSING_ID)},
            "broken_placeholder": {"stdout": gemini_success(BROKEN_PLACEHOLDER)},
            "hang": {"stdout": gemini_success("")[:1], "hang": True},
            "health_ok": {"stdout": gemini_success("OK")},
            "health_auth_required": auth,
        }
        stub = StubCli("gemini").set(**responses.get(scenario, {}))
        which = (lambda _: None) if scenario == "health_not_installed" else stub.which
        return _stub_harness(stub, GeminiCliEngine(which=which))


class OllamaFactory(EngineFactory):
    id = "ollama"

    def make(self, scenario: Scenario) -> Harness:
        retry = {"retry-after": str(int(RETRY_AFTER))}
        mocks: dict[Scenario, OllamaMock] = {
            "success": OllamaMock(chat=chat_response(translations_json(TRANSLATED))),
            "rate_limited": OllamaMock(
                chat=httpx2.Response(429, json={"error": "too many requests"}, headers=retry)
            ),
            "auth_required": OllamaMock(chat=httpx2.Response(401, json={"error": "unauthorized"})),
            "unavailable": OllamaMock(chat=OllamaMock.refused),
            "invalid_json": OllamaMock(chat=chat_response(NOT_JSON)),
            "missing_id": OllamaMock(chat=chat_response(MISSING_ID)),
            "broken_placeholder": OllamaMock(chat=chat_response(BROKEN_PLACEHOLDER)),
            "hang": OllamaMock(chat=OllamaMock.hang),
            "health_ok": OllamaMock(tags=tags_response(["gemma3:latest"])),
            "health_not_installed": OllamaMock(tags=OllamaMock.refused),
            "health_auth_required": OllamaMock(
                tags=httpx2.Response(401, json={"error": "unauthorized"})
            ),
        }
        mock = mocks[scenario]
        engine = OllamaEngine(
            default_model="gemma3", transport=mock.transport, env={}, clock=lambda: NOW
        )
        return Harness(engine=engine, in_flight=mock.started.wait, cleaned_up=mock.idle)


FACTORIES: list[EngineFactory] = [
    FakeFactory(),
    ClaudeSubscriptionFactory(),
    AnthropicApiFactory(),
    CodexCliFactory(),
    GeminiCliFactory(),
    OllamaFactory(),
]
