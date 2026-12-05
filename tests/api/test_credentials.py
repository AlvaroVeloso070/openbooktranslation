"""The Anthropic API key over the API (E12-3, ADR 0010): status, save, remove, no leaks."""

from __future__ import annotations

import logging
from pathlib import Path

import httpx
import keyring
import keyring.errors
import pytest
from keyring.backends import null

from openbooktranslation.engines.base import EngineHealth
from openbooktranslation.engines.credentials import NO_KEYCHAIN_HINT, SERVICE
from openbooktranslation.engines.fake import FakeEngine
from openbooktranslation.engines.registry import EngineInfo, EngineRegistry, get_engine_info
from openbooktranslation.logging import configure_logging
from openbooktranslation.server import ServerOptions, create_app
from openbooktranslation.settings import Settings
from tests.helpers.keychain import MEMORY_BACKEND_NAME, MemoryKeyring

from .conftest import ORIGIN, Api, client_for

KEY = "sk-ant-api03-api-test-key-0000000000-WXYZ"
URL = "/api/engines/anthropic-api/key"
STATUS_URL = "/api/engines/anthropic-api/credential"
HEADERS = {"Origin": ORIGIN}


@pytest.fixture(autouse=True)
def _no_environment_key(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)


async def test_status_save_and_remove(api: Api, memory_keyring: MemoryKeyring) -> None:
    before = (await api.client.get(STATUS_URL)).json()
    assert before == {
        "source": "sdk",
        "stored": False,
        "last4": None,
        "keychain_available": True,
        "backend": MEMORY_BACKEND_NAME,
    }

    saved = await api.client.put(URL, json={"key": KEY}, headers=HEADERS)
    assert saved.status_code == 204
    assert saved.content == b""
    assert memory_keyring.passwords == {(SERVICE, "anthropic-api"): KEY}
    status = (await api.client.get(STATUS_URL)).json()
    assert (status["source"], status["stored"], status["last4"]) == ("keychain", True, "WXYZ")

    removed = await api.client.delete(URL, headers=HEADERS)
    assert removed.status_code == 204
    assert memory_keyring.passwords == {}
    again = await api.client.delete(URL, headers=HEADERS)
    assert again.status_code == 204  # idempotent
    assert (await api.client.get(STATUS_URL)).json()["source"] == "sdk"


async def test_the_environment_wins(api: Api, monkeypatch: pytest.MonkeyPatch) -> None:
    await api.client.put(URL, json={"key": KEY}, headers=HEADERS)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "anything")
    status = (await api.client.get(STATUS_URL)).json()
    assert (status["source"], status["stored"]) == ("environment", True)


async def test_without_a_keychain_saving_is_a_409_with_a_hint(api: Api) -> None:
    keyring.set_keyring(null.Keyring())
    status = (await api.client.get(STATUS_URL)).json()
    assert (status["keychain_available"], status["backend"]) == (False, None)

    response = await api.client.put(URL, json={"key": KEY}, headers=HEADERS)
    assert response.status_code == 409
    error = response.json()["error"]
    assert error["code"] == "keychain_unavailable"
    assert error["hint"] == NO_KEYCHAIN_HINT
    assert KEY not in response.text
    assert (await api.client.delete(URL, headers=HEADERS)).status_code == 204


async def test_a_locked_keychain_is_a_503(api: Api, memory_keyring: MemoryKeyring) -> None:
    memory_keyring.fail_with = keyring.errors.KeyringLocked(f"cannot store {KEY}")
    saved = await api.client.put(URL, json={"key": KEY}, headers=HEADERS)
    removed = await api.client.delete(URL, headers=HEADERS)
    for response in (saved, removed):
        assert response.status_code == 503
        assert response.json()["error"]["code"] == "keychain_error"
        assert "KeyringLocked" in response.json()["error"]["message"]
        assert KEY not in response.text


@pytest.mark.parametrize(
    "body",
    [
        {"key": "too-short"},
        {"key": KEY + " with spaces"},
        {"key": KEY + "é"},
        {"key": KEY * 20},
    ],
    ids=["short", "spaces", "non-ascii", "too-long"],
)
async def test_a_malformed_key_is_a_422_without_echo(
    api: Api, body: dict[str, str], memory_keyring: MemoryKeyring
) -> None:
    response = await api.client.put(URL, json=body, headers=HEADERS)
    assert response.status_code == 422
    error = response.json()["error"]
    assert error["code"] == "validation_error"
    assert error["fields"][0]["path"] == "key"
    assert body["key"] not in response.text
    assert KEY not in response.text
    assert memory_keyring.passwords == {}


@pytest.mark.parametrize(
    "content",
    [
        f'{{"key": "{KEY}"',  # malformed JSON
        f'{{"key": ["{KEY}"]}}',  # wrong type
        f'{{"key": "{KEY}", "extra": "{KEY}"}}',  # unknown field
        f'{{"api_key": "{KEY}"}}',  # missing field
    ],
    ids=["malformed", "wrong-type", "extra-field", "missing"],
)
async def test_invalid_bodies_never_echo_the_key(api: Api, content: str) -> None:
    response = await api.client.put(
        URL, content=content, headers={**HEADERS, "Content-Type": "application/json"}
    )
    assert response.status_code == 422
    assert "input" not in response.text
    assert KEY not in response.text


@pytest.mark.parametrize("engine_id", ["claude-subscription", "codex-cli", "ollama", "fake"])
async def test_other_engines_have_no_key_here(api: Api, engine_id: str) -> None:
    for response in (
        await api.client.get(f"/api/engines/{engine_id}/credential"),
        await api.client.put(f"/api/engines/{engine_id}/key", json={"key": KEY}, headers=HEADERS),
        await api.client.delete(f"/api/engines/{engine_id}/key", headers=HEADERS),
    ):
        assert response.status_code == 404
        assert response.json()["error"]["code"] == "credential_not_supported"


async def test_an_unknown_engine_is_a_404(api: Api) -> None:
    response = await api.client.get("/api/engines/nope/credential")
    assert response.status_code == 404
    assert response.json()["error"]["code"] == "engine_not_found"


async def test_a_cross_origin_request_is_refused(api: Api, memory_keyring: MemoryKeyring) -> None:
    for response in (
        await api.client.put(URL, json={"key": KEY}, headers={"Origin": "https://evil.example"}),
        await api.client.delete(URL, headers={"Origin": "https://evil.example"}),
    ):
        assert response.status_code == 403
        assert response.json()["error"]["code"] == "forbidden_origin"
    assert memory_keyring.passwords == {}


class _CountingEngine(FakeEngine):
    calls = 0

    async def health(self) -> EngineHealth:
        type(self).calls += 1
        return await super().health()


async def test_saving_or_removing_a_key_invalidates_the_cached_health(settings: Settings) -> None:
    _CountingEngine.calls = 0
    base = get_engine_info("anthropic-api")
    info = EngineInfo(
        id=base.id,
        display_name=base.display_name,
        subscription_based=base.subscription_based,
        setup_hint=base.setup_hint,
        capabilities=base.capabilities,
        factory=lambda **_: _CountingEngine(),
    )
    app = create_app(
        settings, engine_registry=EngineRegistry([info]), options=ServerOptions(static_dir=None)
    )
    health = "/api/engines/anthropic-api/health"
    async with client_for(app) as client:
        await client.get(health)
        assert (await client.get(health)).json()["cached"] is True
        await client.put(URL, json={"key": KEY}, headers=HEADERS)
        assert (await client.get(health)).json()["cached"] is False
        await client.delete(URL, headers=HEADERS)
        assert (await client.get(health)).json()["cached"] is False
    assert _CountingEngine.calls == 3


async def test_the_key_never_leaks(
    api: Api, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """Saving and failing requests leave the key in no log, response, setting or database."""
    log_file = configure_logging(logging.DEBUG, api.settings.data_dir)
    project = await api.import_md(tmp_path)
    responses: list[httpx.Response] = []
    with caplog.at_level(logging.DEBUG):
        responses.append(await api.client.put(URL, json={"key": KEY}, headers=HEADERS))
        responses.append(await api.client.get(STATUS_URL))
        responses.append(  # a failed request carrying the key
            await api.client.put(
                URL,
                content=f'{{"key": "{KEY}", "oops": true',
                headers={**HEADERS, "Content-Type": "application/json"},
            )
        )
        responses.append(
            await api.client.put(URL, json={"key": KEY, "extra": KEY}, headers=HEADERS)
        )
        responses.append(  # the key typed into a setting is refused, not stored
            await api.client.put(
                "/api/settings", json={"pipeline_defaults": {"note": KEY}}, headers=HEADERS
            )
        )
        responses.append(
            await api.client.put("/api/settings", json={"max_upload_mb": 50}, headers=HEADERS)
        )
        responses.append(await api.client.get("/api/settings"))
        responses.append(await api.client.get(f"/api/projects/{project.slug}"))

    assert [response.status_code for response in responses[:5]] == [204, 200, 422, 422, 422]
    for response in responses:
        assert KEY not in response.text
        assert KEY[-12:] not in response.text
    for record in caplog.records:
        assert KEY not in record.getMessage()
        assert KEY not in str(record.args)
    assert KEY not in caplog.text
    assert log_file.is_file()
    files = [path for path in api.settings.data_dir.rglob("*") if path.is_file()]
    assert {"project.sqlite", "obt.log", "settings.yaml"} <= {path.name for path in files}
    for path in files:
        assert KEY.encode() not in path.read_bytes(), path
