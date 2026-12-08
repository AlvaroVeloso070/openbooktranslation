"""The Anthropic API key in the OS keychain (ADR 0010).

The key the user types into the settings window (or ``obt engines key set``) is saved with
`keyring <https://github.com/jaraco/keyring>`_ under the service ``openbooktranslation`` and
the username ``anthropic-api``. Only keychains that encrypt the secret on disk are used:
the macOS Keychain, the Windows Credential Locker, the Secret Service, KWallet and libsecret.
Any other backend (``keyrings.alt`` files, ``fail``, ``null``, a chainer without one of
those) means "no keychain", and saving is refused.

Where the ``anthropic-api`` engine gets its credentials, in order:

1. ``ANTHROPIC_API_KEY`` in the environment: the SDK is built with no arguments. Only the
   variable's presence is checked; its value is never read here.
2. A key saved in the keychain: passed to the SDK as ``api_key=``.
3. Otherwise the SDK's own resolution (an ``ant auth login`` profile, ...): we do not look.

The key never leaves the keychain except to go to the official SDK: it is never logged, put
in an exception message, returned by the API or written to our files. Callers get its last
four characters at most. Subscription and CLI engines are not handled here: their vendor's
sign-in stays theirs (ADR 0002).
"""

from __future__ import annotations

import logging
import os
import re
from collections.abc import Mapping
from typing import Literal

import keyring
import keyring.errors
from keyring.backend import KeyringBackend
from keyring.backends.chainer import ChainerBackend
from pydantic import BaseModel, ConfigDict

logger = logging.getLogger(__name__)

SERVICE = "openbooktranslation"
USERNAMES: dict[str, str] = {"anthropic-api": "anthropic-api"}
"""Engines whose key can be kept in the keychain, and their keychain username."""
ENVIRONMENT_VARIABLES: dict[str, str] = {"anthropic-api": "ANTHROPIC_API_KEY"}
"""The variable that, when set, wins over the keychain (only its presence is checked)."""

SECURE_BACKENDS: dict[str, str] = {
    "keyring.backends.macOS": "macOS Keychain",
    "keyring.backends.Windows": "Windows Credential Locker",
    "keyring.backends.SecretService": "Secret Service",
    "keyring.backends.kwallet": "KWallet",
    "keyring.backends.libsecret": "libsecret",
}
"""Modules of the keyring backends that encrypt secrets on disk, with a name for the UI."""

KEY_PATTERN = re.compile(r"[\x21-\x7e]{20,400}")
"""20 to 400 printable ASCII characters without spaces."""
INVALID_KEY_MESSAGE = "an API key is 20 to 400 printable ASCII characters, without spaces"
NO_KEYCHAIN_HINT = (
    "No secure keychain is available on this system (on Linux, start a Secret Service such "
    "as GNOME Keyring or KWallet). Instead, set ANTHROPIC_API_KEY in the environment that "
    "starts OpenBookTranslation, or run `ant auth login`."
)

CredentialSource = Literal["environment", "keychain", "sdk", "none"]


class CredentialError(Exception):
    """Base class of the errors of this module. Messages never contain a key."""


class CredentialNotSupported(CredentialError):
    """The engine does not keep a key in the keychain (its vendor's tool signs in)."""

    def __init__(self, engine_id: str) -> None:
        super().__init__(
            f"the {engine_id} engine has no API key to save here; "
            "it uses its own sign-in or settings"
        )
        self.engine_id = engine_id


class InvalidApiKey(CredentialError, ValueError):
    """The text does not look like an API key."""

    def __init__(self) -> None:
        super().__init__(INVALID_KEY_MESSAGE)


class KeychainUnavailable(CredentialError):
    """There is no secure keychain to save the key in."""

    def __init__(self) -> None:
        super().__init__("no secure keychain is available to save the key")
        self.hint = NO_KEYCHAIN_HINT


class KeychainError(CredentialError):
    """The keychain failed (locked, refused, ...)."""


class KeychainStatus(BaseModel):
    model_config = ConfigDict(frozen=True)

    available: bool
    backend: str | None
    """The keychain's name (``Secret Service``, ``macOS Keychain``, ...), when available."""


class CredentialStatus(BaseModel):
    """What may be said about an engine's credentials (never the key itself)."""

    model_config = ConfigDict(frozen=True)

    source: CredentialSource
    """``environment``: ``ANTHROPIC_API_KEY`` is set and wins; ``keychain``: the saved key is
    used; ``sdk``: neither, so the SDK resolves its own credentials (a profile may exist; we
    do not look); ``none``: the engine has no credentials to resolve."""
    stored: bool
    """Whether a key is saved in the keychain (even when the environment wins)."""
    last4: str | None
    """The last four characters of the saved key."""
    keychain_available: bool
    backend: str | None


_generation = 0


def generation() -> int:
    """A counter bumped whenever a key is saved or removed, so engines that hold a client
    built with the old key can rebuild it."""
    return _generation


def _changed() -> None:
    global _generation
    _generation += 1


# ---------------------------------------------------------------- backends


def backend_name(backend: KeyringBackend) -> str | None:
    """The display name of a secure backend, else ``None``."""
    return SECURE_BACKENDS.get(type(backend).__module__)


def select_backend(backend: KeyringBackend) -> KeyringBackend | None:
    """The secure backend to use: ``backend`` itself, or the first secure backend a chainer
    holds (it is then used directly, so an insecure backend of the chain never gets the
    key). ``None`` when there is none."""
    if backend_name(backend) is not None:
        return backend
    if isinstance(backend, ChainerBackend):
        children: list[KeyringBackend] = list(backend.backends)  # pyright: ignore[reportUnknownMemberType, reportUnknownArgumentType]
        for child in children:
            if backend_name(child) is not None:
                return child
    return None


def _keychain() -> KeyringBackend | None:
    try:
        backend = keyring.get_keyring()
    except Exception as exc:  # a broken keyring configuration means no keychain
        logger.warning("the keyring backend could not be loaded (%s)", type(exc).__name__)
        return None
    return select_backend(backend)


def keychain_status() -> KeychainStatus:
    """Whether a secure keychain is available, and its name."""
    backend = _keychain()
    if backend is None:
        return KeychainStatus(available=False, backend=None)
    return KeychainStatus(available=True, backend=backend_name(backend))


# ---------------------------------------------------------------- keys


def _username(engine_id: str) -> str:
    try:
        return USERNAMES[engine_id]
    except KeyError:
        raise CredentialNotSupported(engine_id) from None


def supports_keychain(engine_id: str) -> bool:
    return engine_id in USERNAMES


def validate_api_key(key: str) -> str:
    """The key without surrounding whitespace; raises :class:`InvalidApiKey`."""
    cleaned = key.strip()
    if KEY_PATTERN.fullmatch(cleaned) is None:
        raise InvalidApiKey
    return cleaned


def save_api_key(engine_id: str, key: str) -> None:
    """Save ``key`` in the keychain for ``engine_id``.

    Raises :class:`CredentialNotSupported`, :class:`InvalidApiKey`,
    :class:`KeychainUnavailable` or :class:`KeychainError`.
    """
    username = _username(engine_id)
    cleaned = validate_api_key(key)
    backend = _keychain()
    if backend is None:
        raise KeychainUnavailable
    name = backend_name(backend)
    try:
        backend.set_password(SERVICE, username, cleaned)  # pyright: ignore[reportUnknownMemberType] - decorated in keyring
    except Exception as exc:
        # Never chain the original exception: its text is the backend's, not ours.
        raise KeychainError(
            f"the keychain ({name}) did not save the key ({type(exc).__name__})"
        ) from None
    _changed()
    logger.info("saved the %s API key in the keychain (%s)", engine_id, name)


def load_api_key(engine_id: str) -> str | None:
    """The key saved for ``engine_id``, or ``None`` (no keychain, nothing saved, or the
    keychain failed: that is logged without details)."""
    username = _username(engine_id)
    backend = _keychain()
    if backend is None:
        return None
    try:
        return backend.get_password(SERVICE, username)
    except Exception as exc:
        logger.warning(
            "could not read the %s API key from the keychain (%s)", engine_id, type(exc).__name__
        )
        return None


def delete_api_key(engine_id: str) -> bool:
    """Remove the saved key; ``False`` when there was none (or no keychain).

    Raises :class:`CredentialNotSupported` or :class:`KeychainError`.
    """
    username = _username(engine_id)
    backend = _keychain()
    if backend is None:
        return False
    try:
        backend.delete_password(SERVICE, username)
    except keyring.errors.PasswordDeleteError:
        return False
    except Exception as exc:
        raise KeychainError(
            f"the keychain ({backend_name(backend)}) did not remove the key ({type(exc).__name__})"
        ) from None
    _changed()
    logger.info("removed the %s API key from the keychain", engine_id)
    return True


def environment_has_key(engine_id: str, env: Mapping[str, str] | None = None) -> bool:
    """Whether the engine's key variable is set. Only its presence is checked."""
    variable = ENVIRONMENT_VARIABLES.get(engine_id)
    environ = os.environ if env is None else env
    return variable is not None and variable in environ


def has_api_key(engine_id: str, env: Mapping[str, str] | None = None) -> bool:
    """Whether a key is available to the engine: its variable is set (only its presence is
    checked) or a key is saved in the keychain. The key itself is not kept or returned. An
    ``ant auth login`` profile is not looked for (the SDK's own business)."""
    return environment_has_key(engine_id, env) or load_api_key(engine_id) is not None


def resolve_api_key(engine_id: str) -> str | None:
    """The key to pass to the SDK as ``api_key=``: the keychain's, unless the environment
    variable is set (then ``None``: the SDK reads it itself), or ``None`` without one."""
    if environment_has_key(engine_id):
        return None
    return load_api_key(engine_id)


def credential_status(engine_id: str) -> CredentialStatus:
    """Where the engine's credentials come from, for the UI and ``obt doctor``."""
    _username(engine_id)
    keychain = keychain_status()
    key = load_api_key(engine_id) if keychain.available else None
    if environment_has_key(engine_id):
        source: CredentialSource = "environment"
    elif key is not None:
        source = "keychain"
    else:
        source = "sdk"
    return CredentialStatus(
        source=source,
        stored=key is not None,
        last4=None if key is None else key[-4:],
        keychain_available=keychain.available,
        backend=keychain.backend,
    )
