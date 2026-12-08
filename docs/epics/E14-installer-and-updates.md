# E14: One-line installer, desktop launcher and opt-in self-update

**Status:** In progress (implemented; waiting for the installer end-to-end workflow on macOS and Windows and for the clean-machine demonstration) · **Depends on:** E10 (published to PyPI, Windows in CI; see *Prerequisites*), E15-1 (tool lookup outside `PATH`) · **MVP:** no

## Goal

A reader on Linux, macOS or Windows pastes one line, or downloads one script, and gets an **OpenBookTranslation** icon in their app menu. Clicking it opens the app in the browser, reuses a running instance instead of starting a second one, and (if the user agreed) keeps the app up to date without them doing anything.

## Context

- [ADR 0001](../adr/0001-python-and-uv.md): distribution with uv; no native binary
- [ADR 0011](../adr/0011-opt-in-update-check.md): opt-in update check, self-update for installer-based installs
- [E10](E10-packaging-and-release.md): wheel, release workflow, `wheel_smoke.py`
- [architecture.md §7](../architecture.md#7-http-api): `obt serve`, local security, no telemetry
- `src/openbooktranslation/server/serve.py`, `src/openbooktranslation/settings.py` (data folder via `platformdirs`)

## Prerequisites (finish E10 first)

- **Done:** add `windows-latest` to the `python` and `package` jobs of `ci.yml` and to the smoke-test matrix of `release.yml`; fix what breaks (likely `engines/subprocess_cli.py::run_cli` process groups, signals in `scripts/wheel_smoke.py`, paths). Update `tests/packaging/test_workflows.py`. Done; see the Windows item in [E10's follow-ups](E10-packaging-and-release.md#notes--follow-ups) for what changed and what only a green Windows CI run confirms.
- Publish `v0.1.0rc1` to TestPyPI, try it on clean machines, then publish `v0.1.0` to PyPI. The installer installs from PyPI.

## Scope

**In:**
- `obt launch` (single instance, opens the browser, quit from the UI)
- desktop shortcuts per OS (`obt shortcuts install|remove`)
- `install.sh` and `install.ps1`, published with every release; `obt uninstall`
- the opt-in update check and self-update (ADR 0011), with its settings and API
- the update toggle and buttons in the About panel; the first-run question about updates (the question itself lives in the E15 assistant; until E15 ships, the About panel asks)
- an installer end-to-end workflow on Linux, macOS and Windows

**Out:**
- engine installation and the first-run assistant (E15)
- native desktop builds (Tauri or similar), signed installers (`.msi`, `.dmg`, `.AppImage`) and OS package managers (`winget`, Homebrew, Flathub): follow-ups below

## Stories

### E14-1 `obt launch`: a single-instance launcher
As a user who starts the app from an icon, I want a second click to bring up the running app, so that I never get two servers fighting over my books.

**Acceptance criteria**
- `obt launch [--no-browser] [--after-update]` starts the server like `obt serve --auto-resume` (free port, loopback) and opens the browser.
- On start it writes `<data>/run/instance.json` (`pid`, `port`, `version`, `started_at`) and removes it on clean exit.
- If the file names a live process whose `GET /api/health` answers, the launcher opens the browser at that port and exits 0. A stale file (dead pid, or no answer within 2 s) is replaced.
- `POST /api/system/quit` shuts the server down gracefully (jobs are resumable); the UI gets a **Quit** item in the sidebar menu and command palette. `obt serve` keeps its current behaviour.
- **Windows:** the shortcut must not leave a console window open. Declare `[project.gui-scripts] obt-app = "openbooktranslation.cli:launch_gui"` and check that `uv tool install` exposes GUI scripts. If it does not, the shortcut starts `obt launch` with a minimized window and the console prints "Keep this window open while you use OpenBookTranslation".

### E14-2 Desktop shortcuts
As a user, I want an icon in my app menu, so that I never need a terminal to start the app.

**Acceptance criteria**
- New module `src/openbooktranslation/desktop.py`: pure functions build each OS's files; a thin layer writes them.
  - **Linux:** `~/.local/share/applications/openbooktranslation.desktop` (XDG, `Categories=Office;`) and PNG icons under `~/.local/share/icons/hicolor/<size>/apps/`.
  - **macOS:** `~/Applications/OpenBookTranslation.app`: `Contents/Info.plist`, `Contents/MacOS/launcher` (a shell script that runs the absolute path of `obt launch`), `Contents/Resources/icon.icns`. Created locally, so it carries no quarantine attribute.
  - **Windows:** `.lnk` files in the Start menu and on the desktop, created by a PowerShell `WScript.Shell` call (no `pywin32`).
- Every shortcut runs the **absolute path** of the launcher resolved at install time, never a bare command name (GUI apps do not get the shell's `PATH`).
- `obt shortcuts install|remove` is idempotent; `--desktop/--no-desktop` controls the extra desktop icon.
- Icons ship in `src/openbooktranslation/assets/icons/`; `scripts/check_dist.py` requires them in the wheel.

### E14-3 Install and uninstall scripts
As a new user, I want one command that installs everything, so that I do not need to know what uv or Python are.

**Acceptance criteria**
- `scripts/install/install.sh` (POSIX `sh`, Linux and macOS) and `scripts/install/install.ps1` (Windows PowerShell 5.1 and 7):
  1. install uv with Astral's official installer when `uv` is not found (also looking in `~/.local/bin` and `%USERPROFILE%\.local\bin`);
  2. `uv tool install --python 3.12 [--upgrade] "openbooktranslation[<extras>]"` (uv downloads a managed Python; no system Python needed);
  3. write `<data>/install.json` with `{"method": "uv-tool", "uv_path": …, "installed_at": …}`;
  4. run `obt shortcuts install`, then `obt launch` unless `--no-launch`.
- Options: `--with pdf,qa` (extras), `--no-launch`, `--no-desktop`; `OBT_INSTALL_SPEC` overrides the package spec (a local wheel, for CI).
- Running the script again upgrades in place and keeps the data folder.
- `release.yml` attaches both scripts to the GitHub release, so the stable URLs are `https://github.com/AlvaroVeloso070/openbooktranslation/releases/latest/download/install.sh` and `…/install.ps1`. The Windows one-liner is `powershell -ExecutionPolicy Bypass -c "irm <url> | iex"`.
- `obt uninstall [--purge] [--yes]` removes the shortcuts and `install.json`, then runs `uv tool uninstall openbooktranslation` from a helper outside the tool's environment. Books stay unless `--purge` (which asks for confirmation and lists what it deletes).
- README and `docs/user-guide.md` lead with the one-liners; the `uvx` route stays documented for terminal users.

### E14-4 Opt-in update check and self-update
As a user who agreed to automatic updates, I want the app to update itself, so that I always have the latest fixes without a terminal.

**Acceptance criteria**
- New module `src/openbooktranslation/updates.py`:
  - `check_latest(client, current)` reads PyPI's JSON exactly as ADR 0011 describes (generic `User-Agent`, 3 s timeout by default) and returns the newest applicable version or `None`; pre-releases only for pre-release installs.
  - `detect_install_method()` returns `uv-tool`, `uvx`, `editable` or `other` from `install.json`, `sys.prefix` and the package metadata.
  - `apply_update(…)` (only for `uv-tool`): copies a small helper script to a temporary folder and starts it, detached, with the base interpreter (`sys._base_executable`, outside the tool's virtual environment, so Windows does not lock the files being replaced). The helper waits for the server's pid to exit, runs `<uv_path> tool upgrade openbooktranslation`, then starts `obt launch --after-update`. On failure it starts the old version with `--after-update` and the error recorded in `<data>/logs/update.log`.
- `settings.yaml`: `updates.auto: bool | None` (default `None`) and `updates.last_check` (ISO time); exposed through `GET/PUT /api/settings`.
- `obt launch` with `updates.auto: true` checks at most once every 24 h with a 2 s timeout; if a newer version exists it applies it before starting the server. Offline or any error: start normally.
- `GET /api/system/update` returns `{current, latest, method, auto, last_check, can_apply, command}`. It contacts PyPI only when `?check=1` (a user click) or when `auto` is true and the 24-hour window has passed. `POST /api/system/update/apply` refuses with 409 `job_running` while a job runs, otherwise starts the helper and shuts the server down.
- About panel (`web/src/features/settings/panels/AboutPanel.tsx`): the toggle "Check for updates automatically", **Check now**, and **Update and restart** when an update is ready; non-`uv-tool` installs show the command instead. After `--after-update` the UI shows a toast "Updated to X" (or the failure).
- `docs/architecture.md` (no-telemetry bullet, `obt launch`, the new routes) and the user guide describe the behaviour.

## Required tests
- [x] `desktop.py`: the `.desktop` file, `Info.plist`, launcher script and PowerShell shortcut command for each OS (OS faked), including paths with spaces and non-ASCII user names; install and remove are idempotent (tmp home).
- [x] Single instance: a live instance file leads to "open browser and exit"; a dead pid or an unanswered health check leads to a fresh start; the file is removed on shutdown.
- [x] `POST /api/system/quit` stops the server (integration test with a real uvicorn on a free port).
- [x] `updates.check_latest` with `httpx.MockTransport`: newer, equal, older, pre-release handling, malformed JSON, timeout → `None`; the request carries no query string, no cookies and the generic `User-Agent`.
- [x] `detect_install_method` for each method (faked `install.json`, `sys.prefix`, metadata).
- [x] The update helper, driven with a fake `uv` script that records its arguments: success relaunches with `--after-update`; failure relaunches the old version and writes `update.log`; it waits for the parent pid.
- [x] **No silent network:** with `updates.auto` `null` or `false`, `obt launch` plus a tour of the API makes no request to `pypi.org` (network guard fixture); `GET /api/system/update` without `?check=1` makes none either.
- [x] The 24-hour throttle and the 2 s timeout fallback.
- [x] `POST /api/system/update/apply` → 409 while a job runs; 400 for non-`uv-tool` installs.
- [ ] Installer scripts: `shellcheck` and `PSScriptAnalyzer` clean (CI step); `tests/packaging/` checks the release workflow attaches them. *The CI step (`installer-lint.yml`) and the packaging tests exist; neither linter has run yet (not installed on the development machine; `test_shellcheck_is_clean` skips without shellcheck).*
- [x] Vitest: the About panel's toggle, check, update-ready and command-only states.
- [x] **Installer end-to-end** (new `.github/workflows/installer-e2e.yml`, on `workflow_dispatch` and called by `release.yml`), on ubuntu, macos and windows: run the script with `OBT_INSTALL_SPEC=<built wheel>`, check the shortcut files exist, run `obt launch --no-browser` and request `/api/health`, then simulate an update (install wheel N, offer N+1 through `--find-links`, apply, check `obt --version`), then `obt uninstall --yes` keeps the data folder. *`scripts/installer_e2e.py` passed locally on Linux (Fedora) with throw-away `HOME`, `XDG_*`, `UV_TOOL_*` and data folders; macOS and Windows run only in CI.*

## Deliverables

- `src/openbooktranslation/desktop.py`, `src/openbooktranslation/updates.py`, the update helper, `assets/icons/`
- `obt launch`, `obt shortcuts`, `obt uninstall` in `cli.py`; routes in `server/routers/system.py`; settings fields
- `scripts/install/install.sh`, `scripts/install/install.ps1`
- `.github/workflows/installer-e2e.yml`; changes to `ci.yml` and `release.yml`
- About panel and Quit action in the web UI
- tests, README, user guide, architecture, CHANGELOG

## Definition of Done
- [ ] Global [Definition of Done](README.md#definition-of-done)
- [ ] The installer end-to-end workflow is green on Linux, macOS and Windows.
- [ ] Demonstrated on clean machines (Fedora or Ubuntu, macOS, Windows 11): one-liner → icon → app opens; second click reuses the instance; with updates on, publishing a new TestPyPI pre-release and reopening the app updates it; `obt uninstall` keeps the books.

## Kick-off prompt
> Implement epic E14 described in `docs/epics/E14-installer-and-updates.md`, following ADR 0011. Check the prerequisites first (Windows in CI, a published release). Build `obt launch` with the single-instance file, the desktop shortcuts, the install scripts and the opt-in self-update, with the tests listed in *Required tests*.

## Notes / follow-ups
- **Implementation notes (2026-12-05):**
  - `uv tool install` exposes GUI scripts: installing the wheel put `obt`, `obt-app` and `openbooktranslation` in `UV_TOOL_BIN_DIR` (uv 0.13.12, Linux; checked with throw-away `UV_TOOL_DIR`/`UV_TOOL_BIN_DIR`). On Windows uv builds `obt-app.exe` with the GUI launcher, so the shortcuts and `install.ps1` use it and fall back to `obt launch` in a minimized window (with the "keep this window open" line) when it is missing. Not yet seen on a real Windows machine.
  - Single instance: besides `run/instance.json`, the launcher holds the OS lock `run/launch.lock` (the per-project `ProjectLock`), so two clicks at once cannot start two servers; the loser waits for the winner's instance file. Only the lock holder replaces a stale file.
  - The update helper (`update_helper.py`, standard library only) also runs `obt uninstall`'s `uv tool uninstall`, for the same reason (Windows cannot remove a running environment). On Windows it waits two more seconds after the app's pid exits, for file handles; unverified.
  - The first-run question lives in the About panel until the E15 assistant asks it. Since E15-6 the assistant asks it; About still asks while `updates.auto` is `null` (installs from before the assistant, or a skipped question) and shows the switch otherwise.
  - The prerequisites (Windows in `ci.yml`, a published PyPI release) are handled separately; the one-liners work only once a release carries the scripts and the package is on PyPI.
- **App window (done, 2026-12-08, [ADR 0018](../adr/0018-app-window-via-chromium-app-mode.md)):** `obt launch` opens the UI in a Chromium-based browser in app mode, with a profile of its own, and closing the last window stops the app (the UI asks first while a translation runs). The browser tab stays the fallback, and `window: browser` chooses it. Still to check by hand: dock grouping on GNOME and KDE (`StartupWMClass`), Edge on Windows, and Chrome on macOS.
- **Native desktop app:** a Tauri shell with a bundled Python sidecar, signed installers and Tauri's signed updater. Needs an Apple Developer ID (notarization) and a Windows code-signing certificate. The app window (ADR 0018) covers most of what a shell would give; revisit if users need native menus or tray icons, a Dock icon of the app's own on macOS, or signed installers.
- **Package managers:** a `winget` manifest, a Homebrew tap and a Flathub entry could replace the scripts for users who prefer them.
- **Install size:** `claude-agent-sdk` wheels bundle a ~400 MB `claude` binary that the app does not use (ADR 0012 decision 5), so an install is about 500 MB. Watch for an SDK option or a slimmer wheel.
- **PDF export adds to every install** (E16, [ADR 0013](../adr/0013-pdf-export-with-typst.md)): the `typst` core dependency is a ~30 MB download (about 81 MB installed), which the one-line installer and every update now fetch too.
- Corporate Windows machines may block `irm | iex` (ExecutionPolicy, AppLocker): document downloading `install.ps1` and running it.
- **No shell commands in the UI** ([ADR 0019](../adr/0019-no-shell-commands-in-the-ui.md), 0.3.1): add-ons (`embed`, `pdf`) install in one click and **Settings → Advanced** restarts the app, through the update helper; the quit screen no longer names `obt launch`. Still showing a command, for a later pass:
  - About's update fallback for installs not made by the installer (`notInstaller` with `status.command`);
  - the install, sign-in and start commands shown in the engine setup (`EngineSetupActions.tsx`, ADR 0012);
  - the `ANTHROPIC_API_KEY` / `ant auth login` alternatives next to the API key field (`ApiKeyField.tsx`).
  - Note: `RESTART_FIELDS` is empty today, so **Restart now** shows only once a setting needs a new server.
