# E10: Packaging, release and user guide

**Status:** Not started · **Depends on:** E06 · **MVP:** yes (last MVP epic)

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
- [ ] **Packaging test:** build the wheel in CI, list its contents, and assert that `server/static/index.html` and the assets are present and that no `web/node_modules` or test fixtures leak in.
- [ ] **Clean-venv smoke test:** CI installs the built wheel into a fresh venv and runs `obt --version` and `obt serve --no-browser`. HTTP GET on `/` returns the UI HTML and `/api/health` returns 200.
- [ ] **Version:** `obt --version` equals the tag version (CI check on tag builds).
- [ ] **Docs link check:** every relative link in `README.md` and `docs/**` resolves. Add this as a pytest test or a CI step.

## Deliverables

- build configuration, `release.yml`, `CHANGELOG.md`, `docs/user-guide.md`
- an updated README
- tests and CI steps

## Definition of Done
- [ ] Global [Definition of Done](README.md#definition-of-done)
- [ ] A release candidate (`v0.1.0rc1`) is published to TestPyPI and installed with `uvx --index-url … openbooktranslation serve` on a clean machine or container.
- [ ] Epics E00–E06 and E10 are marked Done in the index.

## Kick-off prompt
> Implement epic E10 described in `docs/epics/E10-packaging-and-release.md`. Make the wheel include the built UI, add the clean-venv smoke test and the release workflow (trusted publishing), write `docs/user-guide.md` and update the README quick start.

## Notes / follow-ups
-
