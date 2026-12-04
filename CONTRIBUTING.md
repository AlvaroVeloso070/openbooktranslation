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
- `ruff` and `pyright` clean
- docs and ADRs updated
- acceptance criteria demonstrated
- no credential handling

## Building the package

The wheel ships the built web UI (`src/openbooktranslation/server/static/`, git-ignored), so build the UI first:

```bash
pnpm -C web install --frozen-lockfile && pnpm -C web build
uv build                                   # dist/*.tar.gz and dist/*.whl
uv run python scripts/check_dist.py dist/  # the UI is in, nothing else leaks in
uv run python scripts/wheel_smoke.py dist/ # clean venv: obt --version, doctor, serve
```

- The build backend is hatchling. A build hook (`scripts/hatch_build.py`) stops `uv build` with a clear message when the UI is missing; if `pnpm` is on `PATH`, it builds the UI itself. Editable installs (`uv sync`) skip the check.
- The sdist carries the `web/` sources **and** the built UI, so installing from it needs no Node.js. The wheel carries only the built UI.
- The version comes from git tags through `hatch-vcs`: `v0.1.0` → `0.1.0`; an untagged commit builds as something like `0.1.dev19+g1ced091`. There is no version number to edit anywhere.
- The UI build is not checked for staleness: rebuild it after changing `web/`. The release workflow always builds it fresh.

## Releasing

Releases are automated by [`.github/workflows/release.yml`](.github/workflows/release.yml), triggered by pushing a `v*` tag: full CI → build the UI → build the sdist and wheel → check their contents and that the version equals the tag → install the wheel into clean venvs (Linux and macOS, Python 3.12 and 3.13) and smoke-test `obt --version`, `obt doctor` and `obt serve` → publish with PyPI trusted publishing → create the GitHub release with the changelog section.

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
