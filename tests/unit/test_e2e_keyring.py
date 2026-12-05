"""The keychain of the e2e servers (tests/helpers/e2e_keyring.py, ADR 0010).

``web/playwright.config.ts`` sets ``PYTHON_KEYRING_BACKEND=tests.helpers.e2e_keyring.Keyring``;
keyring then loads that class by name, and the settings spec saves and removes a fake key in it.
"""

from __future__ import annotations

import sys

import keyring
import keyring.core
import pytest

from openbooktranslation.engines import credentials
from tests.helpers.keychain import MemoryKeyring

MODULE = "tests.helpers.e2e_keyring"
KEY = "sk-ant-api03-e2e-test-key-0000000000wxyz"


def test_keyring_loads_the_e2e_backend_by_name_and_it_is_accepted(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    # Importing the module accepts it as a secure backend: keep that inside this test.
    monkeypatch.setattr(credentials, "SECURE_BACKENDS", dict(credentials.SECURE_BACKENDS))
    monkeypatch.delitem(sys.modules, MODULE, raising=False)

    backend = keyring.core.load_keyring(f"{MODULE}.Keyring")  # what PYTHON_KEYRING_BACKEND does
    assert isinstance(backend, MemoryKeyring)
    assert type(backend).__module__ == MODULE
    keyring.set_keyring(backend)

    status = credentials.keychain_status()
    assert status.available
    assert status.backend == "In-memory keychain (e2e)"

    credentials.save_api_key("anthropic-api", KEY)
    assert backend.passwords == {(credentials.SERVICE, "anthropic-api"): KEY}
    saved = credentials.credential_status("anthropic-api")
    assert (saved.source, saved.stored, saved.last4) == ("keychain", True, "wxyz")
    assert credentials.delete_api_key("anthropic-api")
    assert backend.passwords == {}
