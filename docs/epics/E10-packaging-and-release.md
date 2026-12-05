# E10: Packaging, release and user guide

**Status:** Done · **Depends on:** E06 · **MVP:** yes (last MVP epic)

## Goal

Ship the MVP. One command, `uvx openbooktranslation serve`, installs and runs the full app with the UI. Releases are versioned and automated, and a user guide explains setup, including how to sign in to the `claude` CLI yourself.

## Context

- [ADR 0001](../adr/0001-python-and-uv.md): distribution with uv
- [ADR 0004](../adr/0004-frontend-sveltekit-static-foliate-js.md): built static assets inside the wheel
- [README](../../README.md): quick start

## Scope

**In:**
- the wheel and sdist build including the built frontend
- version management
- a release workflow (tag → build → test the artifacts → publish to PyPI via trusted publishing → GitHub release)
- `docs/user-guide.md`
- a CHANGELOG
- the README quick start made real

**Out:**
- Native installers and PyInstaller builds: record them as a follow-up if wanted

## Stories

### E10-1 Build includes the UI
As a user, I want the package to include the web UI, so that I don't need Node.

**Acceptance criteria**
- The build backend (hatchling) includes `server/static/**`.
- A build hook or CI step runs `pnpm -C web build` first. The build fails if the static assets are missing in release mode.
- The sdist contains `web/` sources; the wheel contains only the built assets.

### E10-2 Versioning and changelog
As a maintainer, I want predictable versions.

**Acceptance criteria**
- A single version source: the git tag, via `hatch-vcs` (or one documented alternative).
- A `CHANGELOG.md` in Keep a Changelog format. Conventional commits help draft it.

### E10-3 Release workflow
As a maintainer, I want tagging to publish a release automatically, so that releases are reproducible.

**Acceptance criteria**
- `.github/workflows/release.yml`, triggered on `v*` tags:
  1. full CI
  2. build the frontend
  3. build the wheel and sdist
  4. install the wheel into a clean venv, then run a smoke test (`obt --version`, then `obt serve --no-browser` and request `/` and `/api/health`)
  5. publish to PyPI with trusted publishing
  6. create a GitHub release with the changelog section

### E10-4 User guide
As a new user, I want clear setup instructions, so that I can translate my first book in minutes.

**Acceptance criteria**
- `docs/user-guide.md` covers:
  - installing uv
  - running the app
  - choosing an engine:
    - Claude subscription: install Claude Code, run `claude`, run `/login` yourself, and understand usage limits
    - API key: `ant auth login` or `ANTHROPIC_API_KEY`
    - fake, for trying the UI
  - importing, configuring, running, pausing and resuming, reviewing, exporting
  - troubleshooting: engine health hints, rate-limit pauses, DRM errors
  - where data lives, and how to back it up
  - the responsible-use note
- Screenshots come from the E06 Definition of Done.
- The README quick start is updated to the real commands.

## Required tests
- [x] **Packaging test:** build the wheel in CI, list its contents, and assert that `server/static/index.html` and the assets are present and that no `web/node_modules` or test fixtures leak in.
- [x] **Clean-venv smoke test:** CI installs the built wheel into a fresh venv and runs `obt --version` and `obt serve --no-browser`. HTTP GET on `/` returns the UI HTML and `/api/health` returns 200.
- [x] **Version:** `obt --version` equals the tag version (CI check on tag builds).
- [x] **Docs link check:** every relative link in `README.md` and `docs/**` resolves. Add this as a pytest test or a CI step.

## Deliverables

- build configuration, `release.yml`, `CHANGELOG.md`, `docs/user-guide.md`
- an updated README
- tests and CI steps

## Definition of Done
- [x] Global [Definition of Done](README.md#definition-of-done)
- [ ] A release candidate (`v0.1.0rc1`) is published to TestPyPI and installed with `uvx --index-url … openbooktranslation serve` on a clean machine or container. *(Open: needs the maintainer to configure the trusted publishers and push the tag; see [CONTRIBUTING.md](../../CONTRIBUTING.md#releasing). The same wheel was installed into clean venvs locally, Python 3.12 and 3.13.)*
- [x] Epics E00–E06 and E10 are marked Done in the index.

## Kick-off prompt
> Implement epic E10 described in `docs/epics/E10-packaging-and-release.md`. Make the wheel include the built UI, add the clean-venv smoke test and the release workflow (trusted publishing), write `docs/user-guide.md` and update the README quick start.

## Notes / follow-ups

**Done in E10**
- **Build:** hatchling + hatch-vcs replace `uv_build` (no build hooks, no VCS versions there); [ADR 0001](../adr/0001-python-and-uv.md) has an update. `server/static/**` is a build *artifact* (it is git-ignored), so it goes into the wheel and the sdist. The sdist is a whitelist (`only-include`), so local folders (`.claude/`, `.venv/`, caches) cannot leak in; it carries `web/` sources **and** the built UI (installing from the sdist needs no Node.js), but not the guide's screenshots.
- **Build hook** (`scripts/hatch_build.py`): for sdist and wheel builds, a missing `static/index.html` triggers `pnpm -C web install --frozen-lockfile && pnpm -C web build` when pnpm is on PATH, else the build fails with the commands to run. Editable installs (`uv sync`) skip it. The hook does not detect a *stale* UI build; CI and the release always build it fresh.
- **Version:** from the git tag only (`v0.1.0` → `0.1.0`); untagged commits build as `0.1.devN+g<sha>`. `obt --version` reads the installed metadata. Release tags must be canonical PEP 440 (`v0.1.0rc1`).
- **Checks** (`scripts/`, stdlib only, unit-tested in `tests/packaging/`): `check_dist.py` (wheel has the UI, every asset `index.html` references, the fonts, both console scripts; no `web/`, `node_modules`, tests, fixtures, caches; sdist has the web sources and the built UI; optional `--version`), `wheel_smoke.py` (clean venv via uv: `obt --version`, `obt doctor --engine fake`, `obt serve --engine-override fake`, `/api/health`, `/`, one UI script, Ctrl-C exits 0; `--expect-version`), `release_notes.py` (the CHANGELOG section; a pre-release falls back to its final version's section; a missing section fails the release before publishing).
- **CI:** a `package` job (UI build → `uv build` → `check_dist` → `wheel_smoke`, artifacts uploaded). `ci.yml` now runs on branch pushes and PRs, and is called by `release.yml` (`workflow_call`) for tags.
- **Release workflow** (`.github/workflows/release.yml`, `v*` tags): full CI → build → checks with the tag version → smoke tests on Linux and macOS × Python 3.12/3.13 (Windows added later, see *Follow-ups*) → trusted publishing (pre-releases to TestPyPI, environment `testpypi`; finals to PyPI, environment `pypi`) → GitHub release with the changelog section and the artifacts. Never triggered from this branch; `tests/packaging/test_workflows.py` pins its shape. The workflows were not checked with actionlint.
- **Bug found by the clean-venv smoke test:** a fresh install resolves `opentelemetry-api` 1.46, with which FastAPI 0.165's native telemetry treats the default providers as configured and then fails *every request* with a 500. `create_app` now switches FastAPI's telemetry off entirely (`tracing`, `metrics`, `logs`, `operation_spans`, `auto_configure`), which also enforces the "no telemetry" rule (`FASTAPI_OTEL_AUTO_CONFIGURE` can no longer add an exporter). Regression test: `tests/api/test_app.py::test_fastapi_native_telemetry_is_off`. The lockfile stays on `opentelemetry-api` 1.45.3 because 1.46 emits a `DeprecationWarning` on `import fastapi`, which the test suite turns into an error.
- **OpenAPI export:** the checked-in `web/src/lib/api/openapi.json` now has `info.version = "0.0.0"`; with hatch-vcs the app version changes with every commit and would make the file stale. The served `/api/openapi.json` still reports the real version.
- **pyright:** `extraPaths = ["src", "scripts"]` (setting `extraPaths` turns off pyright's automatic `src` lookup).
- **Docs:** [user guide](../user-guide.md) with screenshots from the E06 screenshot spec (light theme, fake engine, in `docs/images/`), README quick start, `CHANGELOG.md` (Keep a Changelog; the MVP is under `[Unreleased]` until the first tag), CONTRIBUTING *Building the package* and *Releasing*, architecture (packaging, no telemetry), testing (packaging tests, link check, `package` job).
- **Docs link check** (`tests/test_docs_links.py`): relative links and `#anchors` (GitHub slugs) in `README.md`, `CONTRIBUTING.md`, `CHANGELOG.md`, `CLAUDE.md` and `docs/**`.

**Follow-ups**
- Release `v0.1.0rc1` to TestPyPI and try it on a clean machine (open DoD item), then `v0.1.0`. Before tagging: configure the trusted publishers and the `pypi`/`testpypi` environments, and rename the CHANGELOG section (CONTRIBUTING.md#releasing).
- When FastAPI supports `opentelemetry-api` ≥ 1.46 without the deprecation warning, upgrade both in `uv.lock`.
- ~~Windows: not in the smoke-test matrix yet.~~ **Done** (prerequisite of [E14](E14-installer-and-updates.md)): `windows-latest` runs the `python` job (ruff, pyright, pytest; Python 3.12) and the `package` job (UI build → `uv build` → `check_dist` → `wheel_smoke`) in `ci.yml`, and the release smoke tests (3.12 and 3.13); macOS was added to the `python` job too (3.12), since E14 ships to macOS and only the release smoke test ran there. `tests/packaging/test_workflows.py` pins the matrices. Fixes:
  - `engines/subprocess_cli.py::run_cli`: on Windows the child starts with `CREATE_NEW_PROCESS_GROUP` and is killed with its tree by `taskkill /T /F /PID` (absolute path under `%SystemRoot%`), then `kill()`; npm installs `codex`/`gemini` as `.cmd` shims, so killing only `cmd.exe` would leave `node.exe` running. Any `OSError` at spawn (e.g. WinError 193) is `CliNotFound`; messages show `codex`, not `codex.cmd`. Temporary working folders are removed best effort (`ignore_cleanup_errors`), also for the subscription engine.
  - `server/serve.py`: `SO_EXCLUSIVEADDRUSE` instead of `SO_REUSEADDR` on Windows (where the latter lets a second server share a busy port); Ctrl-Break (`SIGBREAK`) raises `KeyboardInterrupt` while serving, so `obt serve` stops with "Stopped." and exit code 0 as on Ctrl-C (uvicorn re-raises the signal after its graceful shutdown, and Python's default for `SIGBREAK` kills the process with a failure status).
  - `storage/lock.py`: Windows byte-range locks are mandatory, so the lock is taken on a byte past the end of the file and other processes can still read the holder's pid; the lock file is opened `O_BINARY`.
  - Uploads named like a Windows device (`CON.txt`, `nul.backup.md`) are stored with a leading `_`.
  - `scripts/wheel_smoke.py` decodes the server's output as UTF-8 with replacement (any console code page).
  - `.gitattributes`: text files are checked out with LF everywhere (fixtures and snapshots are compared byte for byte; Windows runners default to `core.autocrlf=true`).
  - Tests: the CLI stub is a `.cmd` file on Windows and `pid_alive` uses `OpenProcess` (`os.kill(pid, 0)` terminates a process there); the fake CLI speaks UTF-8 with `\n`; `socket.socketpair()` passes the network guard (asyncio needs it on Windows); the `obt serve` subprocess test sends `CTRL_BREAK_EVENT`; text files are read and written as UTF-8 explicitly; `~` uses `USERPROFILE`; the symlink test skips without the right to create links; only the fake-`obt` tests of `wheel_smoke.py` (a POSIX script) are skipped on Windows.
  - Console output needs no change: Typer/Click write with `errors="replace"` to pipes and with the wide-character API to consoles, and rich writes to stderr (`backslashreplace`).
- **Unverified until the first Windows CI run** (nobody ran the app on Windows yet): the `taskkill` tree kill and timings with the `.cmd` stub; Ctrl-Break reaching `obt serve` through uv's `obt.exe` launcher with exit code 0; the lock's byte-range offset; `pip-licenses` on Windows-only dependencies (`pywin32-ctypes`, `colorama`); deleting a project folder right after use (Windows cannot rename a folder with an open file in it). Not covered at all: the real `codex`/`gemini`/`claude` tools on Windows, and grandchildren whose parent already exited (`taskkill /T` walks the tree from the leader; a Job Object would catch those, as `start_new_session` does on POSIX). Arguments to `.cmd` shims go through `cmd.exe`; the engines pass only fixed flags, model names and temp paths there (the prompt goes through stdin).
- Native installers or PyInstaller builds: not done (out of scope). The no-terminal install is planned as a uv-based one-line installer with desktop shortcuts and opt-in self-update in [E14](E14-installer-and-updates.md); native builds stay an E14 follow-up.
- Screenshots show a dev version in the sidebar; recapture them for a release if that bothers anyone (`OBT_E2E_SCREENSHOTS=<dir> pnpm -C web exec playwright test --project=main screenshots`).
- Optional: run actionlint on the workflows in CI.
