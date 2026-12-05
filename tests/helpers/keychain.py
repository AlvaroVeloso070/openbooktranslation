"""An in-memory keyring backend: tests never reach the real OS keychain (ADR 0010).

``tests/conftest.py`` installs a fresh :class:`MemoryKeyring` for every test and accepts it as
a secure backend; it also makes loading any real backend fail. Tests of the backend checks
build look-alike backends with :func:`backend_class` (a class that claims to live in a given
module, e.g. ``keyrings.alt.file`` or ``keyring.backends.SecretService``).
"""

from __future__ import annotations

from collections.abc import Iterable

import keyring.errors
from keyring.backend import KeyringBackend
from keyring.backends.chainer import ChainerBackend

MEMORY_BACKEND_NAME = "In-memory keychain (tests)"


class MemoryKeyring(KeyringBackend):
    """Passwords in a dict. ``fail_with`` makes every call raise (a locked keychain)."""

    priority = 1  # pyright: ignore[reportAssignmentType, reportIncompatibleMethodOverride]

    def __init__(self) -> None:
        super().__init__()
        self.passwords: dict[tuple[str, str], str] = {}
        self.fail_with: Exception | None = None

    def _check(self) -> None:
        if self.fail_with is not None:
            raise self.fail_with

    def get_password(self, service: str, username: str) -> str | None:
        self._check()
        return self.passwords.get((service, username))

    def set_password(self, service: str, username: str, password: str) -> None:
        self._check()
        self.passwords[(service, username)] = password

    def delete_password(self, service: str, username: str) -> None:
        self._check()
        if (service, username) not in self.passwords:
            raise keyring.errors.PasswordDeleteError("not found")
        del self.passwords[(service, username)]


def backend_class(module: str) -> type[MemoryKeyring]:
    """A :class:`MemoryKeyring` subclass that claims to be defined in ``module``."""
    return type("Keyring", (MemoryKeyring,), {"__module__": module})


class FakeChainer(ChainerBackend):
    """A chainer over the given backends (the real one discovers the installed ones)."""

    # Claim keyring's module: this one holds MemoryKeyring, which the tests accept as secure.
    __module__ = "keyring.backends.chainer"

    def __init__(self, backends: Iterable[KeyringBackend]) -> None:
        super().__init__()
        self._chain = list(backends)

    @property
    def backends(self) -> list[KeyringBackend]:  # pyright: ignore[reportIncompatibleVariableOverride]
        return self._chain
