"""The Anthropic API key in the OS keychain (E12-3, ADR 0010)."""

from __future__ import annotations

import logging
from collections.abc import Iterator, Mapping

import keyring
import keyring.errors
import pytest
from keyring.backend import KeyringBackend
from keyring.backends import fail, null

from openbooktranslation.engines import credentials
from openbooktranslation.engines.credentials import (
    NO_KEYCHAIN_HINT,
    SERVICE,
    CredentialNotSupported,
    InvalidApiKey,
    KeychainError,
    KeychainUnavailable,
)
from tests.helpers.keychain import MEMORY_BACKEND_NAME, FakeChainer, MemoryKeyring, backend_class

KEY = "sk-ant-api03-test-key-000000000000-WXYZ"


@pytest.fixture(autouse=True)
def _no_environment_key(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)


class RecordingEnviron(Mapping[str, str]):
    """An environment whose values must never be read (only membership is allowed)."""

    def __init__(self, *names: str) -> None:
        self.names = set(names)
        self.reads: list[str] = []

    def __contains__(self, name: object) -> bool:
        return name in self.names

    def __getitem__(self, name: str) -> str:
        self.reads.append(name)
        return "secret-value"

    def __iter__(self) -> Iterator[str]:
        return iter(self.names)

    def __len__(self) -> int:
        return len(self.names)


# ---------------------------------------------------------------- save, load, delete


def test_save_load_and_delete(memory_keyring: MemoryKeyring) -> None:
    before = credentials.generation()
    credentials.save_api_key("anthropic-api", f"  {KEY}\n")
    assert memory_keyring.passwords == {(SERVICE, "anthropic-api"): KEY}  # stripped
    assert credentials.load_api_key("anthropic-api") == KEY
    assert credentials.generation() == before + 1
    assert credentials.delete_api_key("anthropic-api") is True
    assert credentials.load_api_key("anthropic-api") is None
    assert credentials.generation() == before + 2


def test_deleting_a_missing_key_is_not_an_error() -> None:
    before = credentials.generation()
    assert credentials.delete_api_key("anthropic-api") is False
    assert credentials.generation() == before


@pytest.mark.parametrize(
    "key",
    [
        "",
        "short-key",
        "sk-ant with a space inside it",
        "sk-ant-é-non-ascii-000000000000",
        "x" * 401,
        "sk-ant-\x00-control-0000000000000",
    ],
)
def test_invalid_keys_are_refused_without_being_repeated(
    key: str, memory_keyring: MemoryKeyring
) -> None:
    with pytest.raises(InvalidApiKey) as info:
        credentials.save_api_key("anthropic-api", key)
    assert memory_keyring.passwords == {}
    if key:
        assert key not in str(info.value)


def test_only_anthropic_api_keeps_a_key() -> None:
    assert credentials.supports_keychain("anthropic-api")
    for engine in ("claude-subscription", "codex-cli", "gemini-cli", "ollama", "fake"):
        assert not credentials.supports_keychain(engine)
        with pytest.raises(CredentialNotSupported):
            credentials.save_api_key(engine, KEY)
        with pytest.raises(CredentialNotSupported):
            credentials.load_api_key(engine)
        with pytest.raises(CredentialNotSupported):
            credentials.credential_status(engine)


# ---------------------------------------------------------------- backends


@pytest.mark.parametrize(
    "backend",
    [
        fail.Keyring(),
        null.Keyring(),
        backend_class("keyrings.alt.file")(),
        backend_class("keyring.backends.chainer")(),
    ],
    ids=["fail", "null", "plaintext-file", "unknown"],
)
def test_insecure_backends_mean_no_keychain(backend: KeyringBackend) -> None:
    keyring.set_keyring(backend)
    assert credentials.keychain_status() == credentials.KeychainStatus(
        available=False, backend=None
    )
    with pytest.raises(KeychainUnavailable) as info:
        credentials.save_api_key("anthropic-api", KEY)
    assert info.value.hint == NO_KEYCHAIN_HINT
    assert credentials.load_api_key("anthropic-api") is None
    assert credentials.delete_api_key("anthropic-api") is False


@pytest.mark.parametrize(
    ("module", "name"),
    [
        ("keyring.backends.macOS", "macOS Keychain"),
        ("keyring.backends.Windows", "Windows Credential Locker"),
        ("keyring.backends.SecretService", "Secret Service"),
        ("keyring.backends.kwallet", "KWallet"),
        ("keyring.backends.libsecret", "libsecret"),
    ],
)
def test_secure_backends_are_named(module: str, name: str) -> None:
    keyring.set_keyring(backend_class(module)())
    assert credentials.keychain_status() == credentials.KeychainStatus(available=True, backend=name)


def test_a_chainer_is_used_through_its_first_secure_backend() -> None:
    plaintext = backend_class("keyrings.alt.file")()
    secure = backend_class("keyring.backends.SecretService")()
    keyring.set_keyring(FakeChainer([plaintext, secure]))
    assert credentials.keychain_status().backend == "Secret Service"
    credentials.save_api_key("anthropic-api", KEY)
    assert plaintext.passwords == {}  # the insecure backend never gets the key
    assert secure.passwords == {(SERVICE, "anthropic-api"): KEY}


def test_a_chainer_without_a_secure_backend_is_no_keychain() -> None:
    keyring.set_keyring(FakeChainer([backend_class("keyrings.alt.file")(), null.Keyring()]))
    assert not credentials.keychain_status().available


def test_a_broken_keyring_configuration_is_no_keychain(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    def broken() -> KeyringBackend:
        raise RuntimeError("the backend module exploded")

    monkeypatch.setattr(keyring, "get_keyring", broken)
    with caplog.at_level(logging.WARNING):
        assert not credentials.keychain_status().available
    assert "RuntimeError" in caplog.text
    assert "exploded" not in caplog.text


# ---------------------------------------------------------------- keychain failures


def test_a_failing_keychain_on_save_is_a_keychain_error(memory_keyring: MemoryKeyring) -> None:
    memory_keyring.fail_with = keyring.errors.KeyringLocked(f"locked while saving {KEY}")
    with pytest.raises(KeychainError) as info:
        credentials.save_api_key("anthropic-api", KEY)
    assert "KeyringLocked" in str(info.value)
    assert KEY not in str(info.value)
    assert info.value.__cause__ is None
    assert info.value.__suppress_context__


def test_a_failing_keychain_on_delete_is_a_keychain_error(memory_keyring: MemoryKeyring) -> None:
    memory_keyring.fail_with = keyring.errors.KeyringLocked("locked")
    with pytest.raises(KeychainError):
        credentials.delete_api_key("anthropic-api")


def test_a_failing_keychain_on_load_is_logged_without_details(
    memory_keyring: MemoryKeyring, caplog: pytest.LogCaptureFixture
) -> None:
    memory_keyring.fail_with = keyring.errors.KeyringLocked("details from the backend")
    with caplog.at_level(logging.DEBUG):
        assert credentials.load_api_key("anthropic-api") is None
    assert "KeyringLocked" in caplog.text
    assert "details from the backend" not in caplog.text


# ---------------------------------------------------------------- environment and status


def test_the_environment_is_only_checked_for_presence() -> None:
    env = RecordingEnviron("ANTHROPIC_API_KEY")
    assert credentials.environment_has_key("anthropic-api", env)
    assert not credentials.environment_has_key("anthropic-api", RecordingEnviron())
    assert not credentials.environment_has_key("ollama", env)
    assert env.reads == []


def test_resolve_prefers_the_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    credentials.save_api_key("anthropic-api", KEY)
    assert credentials.resolve_api_key("anthropic-api") == KEY
    monkeypatch.setenv("ANTHROPIC_API_KEY", "anything")
    assert credentials.resolve_api_key("anthropic-api") is None


def test_status_without_any_key() -> None:
    status = credentials.credential_status("anthropic-api")
    assert status.model_dump() == {
        "source": "sdk",
        "stored": False,
        "last4": None,
        "keychain_available": True,
        "backend": MEMORY_BACKEND_NAME,
    }


def test_status_with_a_saved_key() -> None:
    credentials.save_api_key("anthropic-api", KEY)
    status = credentials.credential_status("anthropic-api")
    assert (status.source, status.stored, status.last4) == ("keychain", True, "WXYZ")
    assert KEY not in status.model_dump_json()


def test_status_when_the_environment_wins(monkeypatch: pytest.MonkeyPatch) -> None:
    credentials.save_api_key("anthropic-api", KEY)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "anything")
    status = credentials.credential_status("anthropic-api")
    assert (status.source, status.stored, status.last4) == ("environment", True, "WXYZ")


def test_status_without_a_keychain(monkeypatch: pytest.MonkeyPatch) -> None:
    keyring.set_keyring(null.Keyring())
    status = credentials.credential_status("anthropic-api")
    assert status.model_dump() == {
        "source": "sdk",
        "stored": False,
        "last4": None,
        "keychain_available": False,
        "backend": None,
    }
    monkeypatch.setenv("ANTHROPIC_API_KEY", "anything")
    assert credentials.credential_status("anthropic-api").source == "environment"


def test_the_test_run_never_loads_a_real_keyring() -> None:
    # tests/conftest.py makes loading a real backend fail for the whole run.
    with pytest.raises(AssertionError, match="real keyring backend"):
        keyring.core.init_backend()
