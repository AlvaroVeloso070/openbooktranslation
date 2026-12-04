# E00: Foundation (tooling, CI, CLI skeleton)

**Status:** Not started · **Depends on:** none · **MVP:** yes

## Goal

Set up a working Python project skeleton with all quality gates in place, so every later epic starts from green CI:
- `uv` project with src layout
- `obt` CLI entry point
- lint, format and type-check tooling
- pytest with the offline guard and the coverage gate
- pre-commit hooks
- GitHub Actions CI
- settings and logging modules
- a placeholder `web/` app

## Context

- [CLAUDE.md](../../CLAUDE.md): commands and conventions
- [testing.md](../testing.md): tooling, markers, CI
- [architecture.md §2](../architecture.md#2-package-layout): package layout
- [ADR 0001](../adr/0001-python-and-uv.md), [ADR 0006](../adr/0006-license-apache-2.md)

## Scope

**In:**
- `pyproject.toml`
- package skeleton
- `cli.py` with `--version` and placeholder subcommands
- `settings.py` (platformdirs, env overrides)
- `logging.py`
- pytest configuration and the shared `conftest.py`
- ruff and pyright configuration
- pre-commit
- CI workflows
- license allowlist check
- minimal SvelteKit scaffold in `web/` with one passing Vitest test, so the web CI job exists

**Out:**
- Any domain logic (E01+)
- Real UI (E06)

## Stories

### E00-1 Python project skeleton
As a contributor, I want `uv sync && uv run obt --version` to work, so that I can start coding right away.

**Acceptance criteria**
- `pyproject.toml`:
  - project name `openbooktranslation`, `requires-python >=3.12`, Apache-2.0
  - script entry point `obt = "openbooktranslation.cli:app"`
  - a dev dependency group: `pytest`, `pytest-asyncio`, `pytest-cov`, `pytest-socket`, `hypothesis`, `ruff`, `pyright`, `pre-commit`, `pip-licenses`
- Runtime dependencies are limited to what E00 needs: `typer`, `pydantic`, `platformdirs`, `pyyaml`.
- `src/openbooktranslation/__init__.py` exposes `__version__`, read from package metadata.
- `uv.lock` is committed.

### E00-2 Settings and logging
As a developer, I want one place for paths and defaults, so that every module resolves the data directory the same way.

**Acceptance criteria**
- `Settings` (pydantic) holds `data_dir`, `log_level`, `host` (default `127.0.0.1`) and `port` (default `0` = auto).
- `data_dir` resolution order: `--data-dir` flag, then the `OBT_DATA_DIR` env var, then `platformdirs.user_data_dir("openbooktranslation")`.
- `settings.yaml` in the data dir is optional and is validated when present.
- `configure_logging(level)` logs to stderr, plus a rotating file at `<data_dir>/logs/obt.log`.

### E00-3 CLI skeleton
As a user, I want `obt --help` to show the planned commands, so that the shape of the tool is visible early.

**Acceptance criteria**
- Typer app with these commands:
  - `version`
  - `doctor`, which in E00 prints the Python version, the data dir and whether `claude` is on PATH (`shutil.which` only)
  - stubs for `translate`, `projects` and `serve`, each exiting with code 2 and the message "not implemented yet (see docs/epics)"
- A global `--data-dir` option.

### E00-4 Quality gates
As a maintainer, I want lint, type and test gates locally and in CI, so that quality never regresses.

**Acceptance criteria**
- **ruff:** a selected rule set (at least `E,F,I,UP,B,SIM,ASYNC,S,PT,RUF`); the formatter is enabled.
- **pyright:** `strict` for `src/`, `basic` for `tests/`.
- **pytest:**
  - `asyncio_mode=auto`
  - `--cov=openbooktranslation --cov-branch --cov-fail-under=85`
  - markers registered: `live`, `epubcheck`, `slow`
  - `live` tests are skipped unless `OBT_LIVE_TESTS=1`
  - the network is disabled by default (`--disable-socket --allow-unix-socket`)
- **pre-commit:** ruff (lint and format) and basic hygiene hooks.
- **License check:** a script or pytest test runs `pip-licenses` and fails on GPL or AGPL licenses in runtime dependencies.

### E00-5 CI
As a maintainer, I want GitHub Actions to run every gate on each push and PR.

**Acceptance criteria**
- `.github/workflows/ci.yml` with these jobs:
  - `python`: matrix of 3.12 and 3.13; runs `uv sync`, ruff, pyright and pytest
  - `web`: pnpm install, check, vitest, build
- uv and pnpm caching are enabled.
- The `e2e` and `epubcheck` jobs are defined but skipped until their epics land, using an `if:` on the files existing.

### E00-6 Web scaffold
As a frontend contributor, I want a minimal SvelteKit app with tests wired up, so that E06 can start immediately.

**Acceptance criteria**
- `web/` holds SvelteKit + TypeScript with `adapter-static`.
- The build output goes to `../src/openbooktranslation/server/static`.
- Vitest and `@testing-library/svelte` are configured; one test renders the placeholder page.
- Scripts: `dev`, `build`, `check`, `test`, `test:e2e` (Playwright configured with no specs yet; `--pass-with-no-tests`).

## Required tests
- [ ] `tests/unit/test_version.py`: `__version__` matches the package metadata, and `obt version` prints it.
- [ ] `tests/unit/test_settings.py`: `data_dir` precedence (flag > env > platformdirs, with `monkeypatch`); an invalid `settings.yaml` raises a clear validation error; the default host is `127.0.0.1`.
- [ ] `tests/unit/test_cli.py` (Typer `CliRunner`):
  - `--help` lists every command
  - each stub exits with code 2 and the message
  - `doctor` reports `claude` found or not found (patch `shutil.which`)
- [ ] `tests/unit/test_logging.py`: a log file is created in the data dir, and the level is respected.
- [ ] `tests/test_network_guard.py`: opening a socket inside a default test raises.
- [ ] `tests/test_live_marker.py`: a `live`-marked dummy test is skipped without `OBT_LIVE_TESTS`.
- [ ] `tests/test_licenses.py`: no GPL or AGPL in runtime dependencies.
- [ ] `web/src/routes/page.test.ts`: the placeholder page renders.

## Deliverables

- `pyproject.toml`, `uv.lock`, `.pre-commit-config.yaml`, `.github/workflows/ci.yml`
- `src/openbooktranslation/{__init__,cli,settings,logging}.py`
- `tests/conftest.py` and the tests listed above
- `web/` scaffold

## Definition of Done
- [ ] Global [Definition of Done](README.md#definition-of-done)
- [ ] CI is green on a fresh clone.
- [ ] `CLAUDE.md` commands work exactly as written (fix the doc if not).

## Kick-off prompt
> Implement epic E00 described in `docs/epics/E00-foundation.md`. Read `CLAUDE.md`, `docs/testing.md` and `docs/architecture.md` §2 first. Follow the stories in order, write the Required tests, make every gate green, then tick the checklist and update the status in `docs/epics/README.md`.

## Notes / follow-ups
-
