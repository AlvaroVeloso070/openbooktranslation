"""The keychain of the end-to-end servers: in memory, never the real OS keychain (ADR 0010).

``web/playwright.config.ts`` starts ``obt serve`` with
``PYTHON_KEYRING_BACKEND=tests.helpers.e2e_keyring.Keyring`` and the repository root on
``PYTHONPATH``; keyring then loads :class:`Keyring` instead of looking for a real backend.
Importing this module also accepts it as a secure backend (only backends that encrypt the
secret are used, see ``engines/credentials.py``), so the settings window can save, show and
remove a fake key. Saved keys live in the server process and go away with it.
"""

from __future__ import annotations

from openbooktranslation.engines import credentials
from tests.helpers.keychain import MemoryKeyring

BACKEND_NAME = "In-memory keychain (e2e)"


class Keyring(MemoryKeyring):
    """:class:`MemoryKeyring`, loaded by keyring from ``PYTHON_KEYRING_BACKEND``."""


credentials.SECURE_BACKENDS[__name__] = BACKEND_NAME
