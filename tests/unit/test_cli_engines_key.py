"""``obt engines key`` and the credential line of ``obt doctor`` (E12-3, ADR 0010)."""

from __future__ import annotations

import logging
from pathlib import Path

import keyring
import keyring.errors
import pytest
from keyring.backends import null
from typer.testing import CliRunner, Result

from openbooktranslation import cli
from openbooktranslation.cli import app
from openbooktranslation.engines.base import EngineHealth
from openbooktranslation.engines.credentials import SERVICE
from openbooktranslation.engines.fake import FakeEngine
from tests.helpers.keychain import MEMORY_BACKEND_NAME, MemoryKeyring

runner = CliRunner()
KEY = "sk-ant-api03-cli-test-key-0000000000-WXYZ"


@pytest.fixture(autouse=True)
def _setup(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.setattr(cli.shutil, "which", lambda _name: None)
    monkeypatch.setattr(
        cli, "create_engine", lambda engine_id, **_: FakeEngine(health=EngineHealth.ok())
    )


def _prompt(monkeypatch: pytest.MonkeyPatch, answer: str) -> list[str]:
    prompts: list[str] = []

    def fake_getpass(prompt: str = "") -> str:
        prompts.append(prompt)
        return answer

    monkeypatch.setattr(cli.getpass, "getpass", fake_getpass)
    return prompts


def obt(data_dir: Path, *args: str, stdin: str | None = None) -> Result:
    return runner.invoke(app, ["--data-dir", str(data_dir), *args], input=stdin)


def test_set_with_a_hidden_prompt(
    data_dir: Path, memory_keyring: MemoryKeyring, monkeypatch: pytest.MonkeyPatch
) -> None:
    prompts = _prompt(monkeypatch, KEY)
    result = obt(data_dir, "engines", "key", "set", "anthropic-api")
    assert result.exit_code == 0, result.output
    assert prompts == ["anthropic-api API key (hidden): "]
    assert memory_keyring.passwords == {(SERVICE, "anthropic-api"): KEY}
    assert f"Saved the anthropic-api API key in the keychain ({MEMORY_BACKEND_NAME})" in (
        result.stdout
    )
    assert KEY not in result.output


def test_set_from_stdin(data_dir: Path, memory_keyring: MemoryKeyring) -> None:
    result = obt(data_dir, "engines", "key", "set", "--stdin", stdin=KEY + "\n")
    assert result.exit_code == 0, result.output
    assert memory_keyring.passwords == {(SERVICE, "anthropic-api"): KEY}
    assert KEY not in result.output


def test_set_never_takes_the_key_as_an_argument(
    data_dir: Path, memory_keyring: MemoryKeyring
) -> None:
    result = obt(data_dir, "engines", "key", "set", "anthropic-api", KEY)
    assert result.exit_code == 2
    assert memory_keyring.passwords == {}


def test_set_warns_when_the_environment_wins(
    data_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("ANTHROPIC_API_KEY", "anything")
    result = obt(data_dir, "engines", "key", "set", "--stdin", stdin=KEY)
    assert result.exit_code == 0
    assert "ANTHROPIC_API_KEY is set in the environment and wins" in result.stdout


def test_set_an_invalid_key_is_a_usage_error(
    data_dir: Path, memory_keyring: MemoryKeyring, monkeypatch: pytest.MonkeyPatch
) -> None:
    _prompt(monkeypatch, "not a key")
    result = obt(data_dir, "engines", "key", "set")
    assert result.exit_code == 2
    assert "printable ASCII" in result.stderr
    assert "not a key" not in result.output
    assert memory_keyring.passwords == {}


def test_set_without_a_keychain_fails_with_a_hint(data_dir: Path) -> None:
    keyring.set_keyring(null.Keyring())
    result = obt(data_dir, "engines", "key", "set", "--stdin", stdin=KEY)
    assert result.exit_code == 1
    assert "no secure keychain" in result.stderr
    assert "ANTHROPIC_API_KEY" in result.stderr
    assert KEY not in result.output


def test_a_locked_keychain_fails(data_dir: Path, memory_keyring: MemoryKeyring) -> None:
    memory_keyring.fail_with = keyring.errors.KeyringLocked(f"locked {KEY}")
    saved = obt(data_dir, "engines", "key", "set", "--stdin", stdin=KEY)
    removed = obt(data_dir, "engines", "key", "remove")
    for result in (saved, removed):
        assert result.exit_code == 1
        assert "KeyringLocked" in result.stderr
        assert KEY not in result.output


@pytest.mark.parametrize("command", ["set", "remove", "status"])
def test_other_engines_are_usage_errors(data_dir: Path, command: str) -> None:
    unsupported = obt(data_dir, "engines", "key", command, "claude-subscription", stdin=KEY)
    unknown = obt(data_dir, "engines", "key", command, "nope", stdin=KEY)
    assert unsupported.exit_code == 2
    assert "uses its own sign-in" in unsupported.stderr
    assert unknown.exit_code == 2
    assert "unknown engine 'nope'" in unknown.stderr


def test_remove(data_dir: Path, memory_keyring: MemoryKeyring) -> None:
    memory_keyring.passwords[(SERVICE, "anthropic-api")] = KEY
    first = obt(data_dir, "engines", "key", "remove", "anthropic-api")
    second = obt(data_dir, "engines", "key", "remove")
    assert first.exit_code == second.exit_code == 0
    assert "Removed the anthropic-api API key" in first.stdout
    assert "No anthropic-api API key was saved" in second.stdout
    assert memory_keyring.passwords == {}


def test_status(
    data_dir: Path, memory_keyring: MemoryKeyring, monkeypatch: pytest.MonkeyPatch
) -> None:
    nothing = obt(data_dir, "engines", "key", "status")
    assert nothing.exit_code == 0
    assert "Credentials: none saved; the SDK resolves its own" in nothing.stdout
    assert "Saved key: none" in nothing.stdout
    assert f"Keychain: {MEMORY_BACKEND_NAME}" in nothing.stdout

    memory_keyring.passwords[(SERVICE, "anthropic-api")] = KEY
    saved = obt(data_dir, "engines", "key", "status", "anthropic-api")
    assert "Credentials: the key saved in the keychain" in saved.stdout
    assert "Saved key: ends in WXYZ" in saved.stdout
    assert KEY not in saved.output

    monkeypatch.setenv("ANTHROPIC_API_KEY", "anything")
    environment = obt(data_dir, "engines", "key", "status")
    assert "ANTHROPIC_API_KEY in the environment (it wins" in environment.stdout

    keyring.set_keyring(null.Keyring())
    monkeypatch.delenv("ANTHROPIC_API_KEY")
    none = obt(data_dir, "engines", "key", "status")
    assert "Keychain: none available." in none.stdout
    assert "no keychain available" in none.stdout


def test_doctor_shows_the_credential_source_never_the_key(
    data_dir: Path, memory_keyring: MemoryKeyring, monkeypatch: pytest.MonkeyPatch
) -> None:
    memory_keyring.passwords[(SERVICE, "anthropic-api")] = KEY
    result = obt(data_dir, "doctor", "--engine", "anthropic-api")
    assert result.exit_code == 0
    assert (
        f"    credentials: the key saved in the keychain ({MEMORY_BACKEND_NAME})" in result.stdout
    )
    assert KEY not in result.output
    assert "WXYZ" not in result.output

    monkeypatch.setenv("ANTHROPIC_API_KEY", "anything")
    env = obt(data_dir, "doctor", "--engine", "anthropic-api")
    assert "credentials: ANTHROPIC_API_KEY in the environment" in env.stdout

    other = obt(data_dir, "doctor", "--engine", "fake")
    assert "credentials:" not in other.stdout


def test_the_cli_never_leaks_the_key(
    data_dir: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """Saving through the CLI and failing attempts leave the key in no log or file."""
    _prompt(monkeypatch, KEY + " trailing words")
    with caplog.at_level(logging.DEBUG):
        results = [
            obt(data_dir, "engines", "key", "set"),  # refused: not a key
            obt(data_dir, "engines", "key", "set", "--stdin", stdin=KEY),
            obt(data_dir, "engines", "key", "status"),
            obt(data_dir, "doctor"),
        ]
    assert [result.exit_code for result in results] == [2, 0, 0, 0]
    for result in results:
        assert KEY not in result.output
    assert KEY not in caplog.text
    for record in caplog.records:
        assert KEY not in record.getMessage()
    files = [path for path in data_dir.rglob("*") if path.is_file()]
    assert "obt.log" in {path.name for path in files}
    for path in files:
        assert KEY.encode() not in path.read_bytes(), path
