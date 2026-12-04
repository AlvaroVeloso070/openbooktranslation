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

## Architecture decisions

Significant decisions (new dependency families, storage format changes, new engine types, license-affecting deps) need an ADR in [docs/adr/](docs/adr/). Copy the format of an existing one and use the next number.

## Credentials

Never commit, log, read or store LLM credentials. The subscription engines rely on the official CLIs/SDKs to authenticate. See [ADR 0002](docs/adr/0002-llm-engines-via-user-owned-cli-no-credentials.md).
