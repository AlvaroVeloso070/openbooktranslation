# Contributing to OpenBookTranslation

Thanks for your interest! This project is built epic by epic; see [docs/epics/README.md](docs/epics/README.md) for what is planned and what is in progress.

## Development setup

Prerequisites:
- Python 3.12+ and [uv](https://docs.astral.sh/uv/)
- Node.js 22+ and [pnpm](https://pnpm.io/) (only for the web UI)
- Optional:
  - the `claude` CLI, logged in with your own account, to try the subscription engine
  - `ANTHROPIC_API_KEY`, for the API engine
  - Java + [epubcheck](https://github.com/w3c/epubcheck), for EPUB validation tests

```bash
git clone https://github.com/AlvaroVeloso070/openbooktranslation.git && cd openbooktranslation
uv sync
uv run pre-commit install
uv run pytest
pnpm -C web install && pnpm -C web test
```

You can develop the whole app without any LLM account: use the `fake` engine.

### The web UI

The UI in `web/` is a React + TypeScript app (Vite, Tailwind CSS, shadcn/ui; [ADR 0009](docs/adr/0009-frontend-react-shadcn.md)). Its layout and conventions are in [web/README.md](web/README.md) and [architecture §8](docs/architecture.md#8-web-ui).

```bash
uv run obt serve --port 8765 --engine-override fake   # the API, with the fake engine
pnpm -C web dev                                       # Vite dev server; proxies /api to port 8765
pnpm -C web lint && pnpm -C web check && pnpm -C web test
pnpm -C web build                                     # into src/openbooktranslation/server/static
pnpm -C web test:e2e                                  # Playwright, after build (first: pnpm -C web exec playwright install chromium)
```

- After an API change, run `uv run python -m openbooktranslation.server.openapi`, then `pnpm -C web gen:api`; tests fail while either generated file is stale.
- Components from shadcn/ui live in `web/src/components/ui/` and are ours to edit. New npm dependencies must have a permissive licence (MIT, ISC, BSD, Apache-2.0); list them in the pull request.
- UI changes that are visible come with updated screenshots in `docs/images/` when a documented screen changes (1280×800, Paper theme, fake engine).

## Test policy (mandatory)

- Every change that touches behaviour comes with tests. Pull requests without tests for new behaviour are not merged.
- The default test run (`uv run pytest`) must be **offline**: no network, no real LLM calls.
- Tests that hit a real engine are marked `@pytest.mark.live`. They are skipped unless `OBT_LIVE_TESTS=1` is set.
- Branch coverage on `src/` must stay **≥ 85%**. CI enforces it.
- Bug fixes start with a failing test that reproduces the bug.

Details are in [docs/testing.md](docs/testing.md).

## Branches and commits

- Branch names: `epic/E03-engines`, `feat/<short-topic>`, `fix/<short-topic>`, `docs/<short-topic>`.
- Commits follow [Conventional Commits](https://www.conventionalcommits.org/): `feat(epub): rewrite xhtml in place`, `test(pipeline): cover resume after crash`, `docs(adr): add 0007`.
- Keep pull requests focused: one story, or a few small related stories, per PR.

## Definition of Done

A change is done when it meets the global [Definition of Done](docs/epics/README.md#definition-of-done):
- tests added and green
- coverage gate kept
- `ruff` and `pyright` clean; for UI changes, `pnpm -C web lint`, `check`, `test` and `build`
- docs and ADRs updated
- acceptance criteria demonstrated
- no credential handling

## Building the package

The wheel ships the built web UI (`src/openbooktranslation/server/static/`, git-ignored), so build the UI first:

```bash
pnpm -C web install --frozen-lockfile && pnpm -C web build
uv build                                   # dist/*.tar.gz and dist/*.whl
uv run python scripts/check_dist.py dist/  # the UI is in, nothing else leaks in
uv run python scripts/wheel_smoke.py dist/ # clean venv: obt --version, doctor, a PDF export, serve
```

- The build backend is hatchling. A build hook (`scripts/hatch_build.py`) stops `uv build` with a clear message when the UI is missing; if `pnpm` is on `PATH`, it builds the UI itself. Editable installs (`uv sync`) skip the check.
- The sdist carries the `web/` sources **and** the built UI, so installing from it needs no Node.js. The wheel carries only the built UI.
- The version comes from git tags through `hatch-vcs`: `v0.1.0` → `0.1.0`; an untagged commit builds as something like `0.1.dev19+g1ced091`. There is no version number to edit anywhere.
- The UI build is not checked for staleness: rebuild it after changing `web/`. The release workflow always builds it fresh.

## Releasing

Releases are automated by [`.github/workflows/release.yml`](.github/workflows/release.yml), triggered by pushing a `v*` tag: full CI → build the UI → build the sdist and wheel → check their contents and that the version equals the tag → install the wheel into clean venvs (Linux, macOS and Windows, Python 3.12 and 3.13) and smoke-test `obt --version`, `obt doctor` and `obt serve` → run the installer end-to-end workflow (`installer-e2e.yml`: shellcheck and PSScriptAnalyzer, then on Linux, macOS and Windows `scripts/installer_e2e.py` installs a locally built `99.0.0` wheel with `install.sh`/`install.ps1`, checks the shortcuts, launches, reuses and quits the app, updates it to `99.0.1` through the API and uninstalls it) → publish with PyPI trusted publishing → create the GitHub release with the changelog section, the artifacts and the installer scripts `install.sh` and `install.ps1` (the one-liners download them from `…/releases/latest/download/`, so the newest release always serves the current scripts).

The installer end-to-end workflow can also be started by hand (Actions → Installer end-to-end → Run workflow). To try `install.sh` locally without touching your setup, point it at a wheel and at throw-away folders: `OBT_INSTALL_SPEC=dist/openbooktranslation-….whl UV_TOOL_DIR=/tmp/t/tools UV_TOOL_BIN_DIR=/tmp/t/bin XDG_DATA_HOME=/tmp/t/share HOME=/tmp/t/home OBT_DATA_DIR=/tmp/t/data sh scripts/install/install.sh --no-launch`. The app icons in `src/openbooktranslation/assets/icons/` are generated by `uv run python scripts/make_icons.py` and committed.

| Tag | Published to | GitHub release |
|---|---|---|
| `v0.1.0` | PyPI | release |
| `v0.1.0rc1`, `v0.1.0b1`, `v0.1.0a1` | TestPyPI | pre-release |

Tags must be the PEP 440 version with a `v` prefix (`v0.1.0rc1`, not `v0.1.0-rc.1`), or the version check fails.

**One-time setup** (repository maintainers):

1. On [PyPI](https://pypi.org/manage/account/publishing/) and on [TestPyPI](https://test.pypi.org/manage/account/publishing/), add a *pending trusted publisher* for the project `openbooktranslation`: owner `AlvaroVeloso070`, repository `openbooktranslation`, workflow `release.yml`, environment `pypi` (on PyPI) or `testpypi` (on TestPyPI). No API token is created or stored.
2. In the GitHub repository settings, create the environments `pypi` and `testpypi`. Restricting them to `v*` tags and requiring a reviewer for `pypi` is recommended.

**Each release:**

1. In `CHANGELOG.md`, rename `## [Unreleased]` to `## [X.Y.Z] - YYYY-MM-DD` (drop its "rename this section" note), start a new empty `## [Unreleased]` above it, and update the links at the bottom. A pre-release uses its own section (`## [X.Y.ZrcN]`) when there is one, else the `X.Y.Z` section. The workflow fails before publishing if the section is missing. `git log --oneline vPREVIOUS..` (conventional commits) helps draft it.
2. Commit, then tag and push: `git tag vX.Y.Z && git push origin vX.Y.Z`.
3. Follow the run in the Actions tab.

Try a release candidate first, on a clean machine or container:

```bash
uvx --index https://test.pypi.org/simple/ --index-strategy unsafe-best-match \
    --from 'openbooktranslation==X.Y.ZrcN' obt serve
```

TestPyPI carries only some of the dependencies (the rest come from PyPI). If the resolution picks odd versions, run the wheel attached to the GitHub pre-release instead: `uvx --from <wheel URL> obt serve`.

## Architecture decisions

Significant decisions (new dependency families, storage format changes, new engine types, license-affecting deps) need an ADR in [docs/adr/](docs/adr/). Copy the format of an existing one and use the next number.

## Credentials

Never commit, log, read or store LLM credentials. The subscription engines rely on the official CLIs/SDKs to authenticate. See [ADR 0002](docs/adr/0002-llm-engines-via-user-owned-cli-no-credentials.md).
