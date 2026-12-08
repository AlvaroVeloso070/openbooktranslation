# ADR 0011: Opt-in update check and self-update for installer-based installs

- **Status:** Accepted (amends the "no telemetry" rule in [architecture.md](../architecture.md#7-http-api); the update helper also installs add-ons and restarts the app since [ADR 0019](0019-no-shell-commands-in-the-ui.md))
- **Date:** 2026-12-05

## Context

Until now the app has made no network request that the user did not start: the only outbound traffic is the engine calls of a translation job, and FastAPI's telemetry is switched off. Updating is manual (`uv tool upgrade openbooktranslation` or `uvx openbooktranslation@latest serve`), which the target audience (readers and translators who start the app from a desktop icon, [E14](../epics/E14-installer-and-updates.md)) will not do. They end up on old versions with fixed bugs.

A self-updating app has to learn that a new version exists, which means asking a server. That request reveals an IP address and a timestamp to the server, even with nothing else in it. The project's privacy stance does not allow doing this behind the user's back.

## Decision

1. **The update check is off until the user says yes.** `settings.yaml` gets `updates.auto: true | false | null`. `null` (the default, also for existing installs) means "not asked yet"; the first-run assistant and the About panel ask once and store the answer. Only `true` allows automatic checks.
2. **The only request is a read of PyPI's public JSON**: `GET https://pypi.org/pypi/openbooktranslation/json`, through `httpx`, with a generic `User-Agent` (`openbooktranslation-update-check`), no cookies, no query string and nothing that identifies the user, the machine, the installed version, the books or the engines. The response is compared locally with the installed version (`packaging.version`); pre-releases are ignored unless the installed version is itself a pre-release.
3. **Frequency and failure:** at most one automatic check every 24 hours, done by the launcher (`obt launch`) with a 2-second timeout. Any failure (offline, proxy, PyPI down) is silent and logged at DEBUG; the app starts normally.
4. **A user click is always allowed.** "Check now" in the About panel (`GET /api/system/update?check=1`) works whatever `updates.auto` says, because the user asked for it.
5. **Applying an update** happens only for installs made by the official installer script (`install.json` in the data folder says `method: "uv-tool"`, and `sys.prefix` lies under `uv tool dir`):
   - with `updates.auto: true` the launcher applies a newer version before starting the server;
   - otherwise the UI offers "Update and restart".
   - The upgrade runs `uv tool upgrade openbooktranslation` (which keeps the installed extras) from a helper process that runs outside the tool's virtual environment, waits for the server to exit, upgrades, and starts the app again. If the upgrade fails, the old version starts and the error goes to `logs/update.log` and to the UI.
   - Other installs (`uvx`, `pip`, editable checkouts) only show the command to run.
6. **Nothing else phones home.** No download counter, no crash reports, no usage statistics. The engine CLIs' own update mechanisms are theirs and are not driven by us.

## Consequences

- Users who opt in stay current without doing anything; users who decline (or never answer) see no network traffic from the app beyond their own translation jobs.
- Releases now reach users within a day, so a bad release spreads faster. The release workflow's smoke tests and the installer end-to-end workflow ([E14](../epics/E14-installer-and-updates.md)) gate every tag, and a broken release is fixed by publishing a newer one (PyPI cannot replace files; yanking stops new installs).
- One new explicit dependency, `packaging` (Apache-2.0/BSD), already present transitively.
- A test asserts that with `updates.auto` set to `null` or `false`, starting and using the app makes no request to PyPI.

## Alternatives considered

- **Check on by default, opt-out in settings:** more users stay current, but it breaks the promise that the app makes no request the user did not ask for. Rejected by the maintainer (2026-12-05).
- **Notify only, never apply:** simpler, but the audience would still need a terminal to update.
- **Check GitHub Releases instead of PyPI:** the installed package comes from PyPI, so PyPI is the source of truth; GitHub's API also rate-limits anonymous clients.
- **A native auto-updater (Tauri, Sparkle, MSIX):** needs signed native builds; recorded as a follow-up in E14.

## Revisit when

- A native desktop build ships with its own signed updater.
- The project gets its own update channel (for example, staged rollouts).
