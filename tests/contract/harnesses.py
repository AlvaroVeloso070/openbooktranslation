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
from typing import Literal, cast

import anthropic

from openbooktranslation.engines.anthropic_api import AnthropicApiEngine
from openbooktranslation.engines.base import (
    BlockIn,
    Engine,
    EngineHealth,
    HealthStatus,
    TranslationRequest,
)
from openbooktranslation.engines.claude_subscription import ClaudeSubscriptionEngine
from openbooktranslation.engines.errors import AuthRequired, EngineUnavailable, RateLimited
from openbooktranslation.engines.fake import FakeEngine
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


FACTORIES: list[EngineFactory] = [FakeFactory(), ClaudeSubscriptionFactory(), AnthropicApiFactory()]
