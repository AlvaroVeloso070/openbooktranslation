# ADR 0010: The Anthropic API key can be saved in the OS keychain

- **Status:** Accepted (amends decision 3 of [0002](0002-llm-engines-via-user-owned-cli-no-credentials.md))
- **Date:** 2026-12-04

## Context

ADR 0002 lets the `anthropic-api` engine use only the official SDK's own credential resolution: the `ANTHROPIC_API_KEY` environment variable or an `ant auth login` profile. We store nothing.

That works for people at ease with a terminal, but the web UI is meant for readers and translators who are not. They have no clear place to set an environment variable for a server started from a desktop shortcut, and `ant auth login` is one more tool to install. The v2 settings window (ADR 0009) needs a field where the user pastes an API key once and it keeps working.

Writing the key to our own files (`settings.yaml`, the project database) would put a secret in plain text in places that get backed up, synced and shared in bug reports. Every desktop OS already has a store made for this: the macOS Keychain, the Windows Credential Manager, and the Secret Service on Linux (GNOME Keyring, KWallet).

ADR 0002's terms analysis is unchanged: API keys are the access Anthropic offers to developers and products. What this ADR changes is where a key the user typed into our UI may live. Subscription sign-ins are not affected.

## Decision

1. **The `anthropic-api` key may be saved in the OS keychain**, through the [`keyring`](https://github.com/jaraco/keyring) library (MIT; its backends' dependencies are MIT, BSD or Apache).
   - It is saved under the service `openbooktranslation` with the username `anthropic-api`.
   - Only keychain backends that encrypt the secret on disk are used: macOS Keychain, Windows Credential Locker, Secret Service, KWallet and libsecret.
   - Every other backend is refused, including plain-text or file-based backends from `keyrings.alt`, the `fail` and `null` backends, and a chainer without one of the backends above. Then the keychain counts as *unavailable*.
2. **Where the engine gets its credentials, in order:**
   1. `ANTHROPIC_API_KEY` in the environment: the SDK is built with no arguments, as before. An explicit environment always wins.
   2. A key saved in the keychain: it is read when the engine builds its client and passed as `api_key=` to `anthropic.AsyncAnthropic`. It is held in memory by that client only.
   3. Otherwise, the SDK's own resolution, unchanged (`ANTHROPIC_AUTH_TOKEN`, an `ant auth login` profile, ...).
   - Saving or removing a key drops the engine's cached client, so the next request uses the new key.
3. **The key never leaves the keychain except to go to the official SDK.**
   - It is never written to our files (`settings.yaml`, project folders, databases, exports, logs).
   - It is never logged at any level, never put in an exception message, and never returned by the API.
   - The API reports only:
     - whether a key is saved;
     - its last four characters;
     - the source in use (`environment`, `keychain`, `sdk` or `none`);
     - the keychain backend's name;
     - whether a keychain is available.
   - A key that comes from the environment is never read to compute anything; only its presence is reported.
4. **Ways to set the key:**
   - **Web UI:** `PUT /api/engines/anthropic-api/key` with the key in the JSON body, and `DELETE` on the same path. `GET /api/engines/anthropic-api/credential` returns the status above.
     - These routes are behind the existing local-only protections: loopback bind, `Host` check and same-origin `Origin` check.
     - A validation error on these routes must not echo the submitted value. FastAPI's default 422 body includes the input, so those routes strip it.
   - **CLI:** `obt engines key set anthropic-api` reads the key with a hidden prompt, or from stdin with `--stdin`, never from an argument, which would end up in the shell history. `obt engines key remove anthropic-api` and `obt engines key status` mirror the API.
   - When no keychain is available (a headless Linux server without a Secret Service, for example), saving is refused with a clear message pointing to `ANTHROPIC_API_KEY` or `ant auth login`. The UI shows the same.
5. **Everything else in ADR 0002 stands.**
   - Subscription and CLI engines (`claude-subscription`, `codex-cli`, `gemini-cli`) keep their vendor's own sign-in. We never read, store, copy or forward their credential files or OAuth tokens, and we never automate their login.
   - The keychain is used for the user's API key only. Nothing else goes there.
6. **Tests never touch the real keychain.**
   - An autouse fixture installs an in-memory backend for the whole test run; `tests/credential_guard.py` keeps failing any read of `~/.claude`, `~/.codex` or `~/.gemini`.
   - A test checks that a saved key does not appear in log records, error responses, `settings.yaml` or the project database.

## Consequences

- Users of the web UI can use the API engine without a terminal; the key survives restarts and is protected by the OS.
- Behaviour is unchanged for users who set `ANTHROPIC_API_KEY` or use `ant auth login`.
- One new core dependency (`keyring`, plus `SecretStorage` and `jeepney` on Linux and `pywin32-ctypes` on Windows), all permissive. `tests/test_licenses.py` must accept them.
- On Linux the keychain may prompt to unlock, or be missing on headless systems; the env-var path remains for those.
- CLAUDE.md rule 2 and the architecture document change to name the keychain as an allowed source for API keys.

## Alternatives considered

- **Keep env-only (ADR 0002 as it was):** the safest, but it leaves the web UI without a usable way to set the key, which is the main ask.
- **Our own encrypted file:** we would have to manage an encryption key, which ends up next to the file or in the keychain anyway. It is weaker than the OS store and is our code to get wrong.
- **Store the key in `settings.yaml`:** plain text in a file users back up and paste into bug reports. Rejected.
- **Write `ANTHROPIC_API_KEY` to the user's shell profile:** edits files we do not own, does not reach apps started from the desktop, and still leaves plain text on disk.

## Revisit when

- Another API-key engine needs the same thing (a Gemini API key for `gemini-cli`, for example). The same mechanism would pass the key to the vendor's tool through its documented environment variable, under a new username. That needs its own ADR, because it hands a key to a subprocess.
- Anthropic's SDK ships its own keychain-backed credential store.
