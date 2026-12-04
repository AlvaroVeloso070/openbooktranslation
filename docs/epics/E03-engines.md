# E03: Engine abstraction, fake and Claude engines

**Status:** Not started · **Depends on:** E00 · **MVP:** yes

## Goal

Provide one `Engine` interface with three implementations:
- `fake`, for tests and development
- `claude-subscription`, the user's own Claude login through the official `claude-agent-sdk`
- `anthropic-api`, the user's API key or `ant auth login` profile

All three are verified by a shared contract test suite, and **none ever touches credentials**.

## Context

- [architecture.md §5](../architecture.md#5-engines): protocol, errors, engine notes
- [ADR 0002](../adr/0002-llm-engines-via-user-owned-cli-no-credentials.md): legal and credential rules (**read this first**)
- [testing.md: engine contract suite](../testing.md#the-engine-contract-suite)
- Official docs to check during implementation (APIs move fast; do not guess option names):
  - [Agent SDK overview](https://code.claude.com/docs/en/agent-sdk/overview), [Python SDK reference](https://code.claude.com/docs/en/agent-sdk/python)
  - [Headless mode](https://code.claude.com/docs/en/headless)
  - [Anthropic Python SDK](https://github.com/anthropics/anthropic-sdk-python)

## Scope

**In:**
- `engines/{base,errors,registry,fake,claude_subscription,anthropic_api}.py`
- `TranslationRequest`, `TranslationResult`, `Usage`, `EngineHealth` and `EngineCapabilities` models
- shared JSON output parsing and validation (ids + placeholders, using E01's `placeholders.validate` when available; otherwise a minimal validator, unified later)
- contract suite
- one `live` smoke test per real engine

**Out:**
- Prompt templates and chunking (E04)
- Codex, Gemini and Ollama (E09)

## Stories

### E03-1 Engine protocol, models and errors
As the pipeline, I want a single interface for every LLM backend, so that stages never depend on a vendor.

**Acceptance criteria**
- `Engine` protocol with `id`, `capabilities`, `health()`, `translate()` and `complete_json()`, as in architecture §5.
- Typed errors in `engines/errors.py`: `RateLimited(retry_after)`, `AuthRequired`, `EngineUnavailable`, `InvalidOutput(details)`, and the base `EngineError`.
- `parse_translation_output(raw, request)` handles the JSON (tolerating a fenced code block), checks that the id set matches exactly, validates placeholders, and raises `InvalidOutput` with a precise reason.
- A registry maps engine id to a factory plus metadata (display name, `subscription_based`, a setup hint shown in the UI).

### E03-2 FakeEngine
As a developer, I want a deterministic engine, so that I can build and test everything without an account.

**Acceptance criteria**
- Modes:
  - `identity`
  - `prefix` (configurable prefix)
  - `scripted` (a queue of results or exceptions)
  - `fail` (always raises a given error)
- Optional artificial latency, driven by an injectable clock or sleep.
- Reports synthetic usage. `health()` is configurable.

### E03-3 ClaudeSubscriptionEngine
As a user with a Claude plan, I want to translate with my own subscription, so that I don't pay for API usage separately.

**Acceptance criteria**
- Uses `claude-agent-sdk`. Each translate call is configured as:
  - a single turn, with **no tools allowed**
  - our system prompt
  - the requested model (and effort, if the SDK exposes it)
  - an **isolated temporary working directory**
  - **no user or project settings, memory, skills or plugins loaded**

  Look up the exact option names in the SDK docs, and cite them in a code comment.
- `health()`:
  - `claude` missing from PATH → `not_installed`, with a setup hint
  - a minimal probe fails with an authentication error → `auth_required`, with the hint "run `claude` and `/login`"
  - otherwise `ok`

  It never reads any file under `~/.claude`, and never inspects environment variables holding tokens.
- Maps SDK errors and result messages: usage or rate limits → `RateLimited` (parse the reset time when available); auth → `AuthRequired`; process failures → `EngineUnavailable`; bad output → `InvalidOutput`.
- Collects usage when the SDK reports it.
- Cancellation kills the underlying process; no orphans.
- Concurrency is bounded by a semaphore, configurable, default 1.

### E03-4 AnthropicApiEngine
As a user with an API key, I want an alternative engine, so that I'm not dependent on subscription terms.

**Acceptance criteria**
- Uses the official `anthropic` SDK with zero-argument client construction, so its standard credential resolution applies. Nothing is stored by us.
- **Requests:**
  - streaming, with a final-message helper
  - prompt caching on the system prompt
  - structured output via JSON-schema output config where supported
  - default model `claude-opus-5-5`
- Typed SDK exceptions map to our errors: `RateLimitError` → `RateLimited` with `retry-after`; authentication and permission errors → `AuthRequired`; connection errors and 5xx → `EngineUnavailable`. A `refusal` stop reason → `EngineError` with the category.
- Usage, including cache reads, is reported.

### E03-5 Contract suite and live smoke tests
As a maintainer, I want every engine held to the same behaviour, so that the pipeline can trust any engine.

**Acceptance criteria**
- `tests/contract/` is parametrized over factories for `fake`, `claude-subscription` (mocked SDK) and `anthropic-api` (mocked client); see [testing.md](../testing.md#the-engine-contract-suite).
- A credential-access guard fixture patches `open` and `Path.open` and fails if any path under `~/.claude`, `~/.codex` or `~/.gemini` is opened.
- `@pytest.mark.live` smoke tests translate a one-block chunk ("Hello, world." → target `pt-BR`) and assert structure only.

## Required tests
- [ ] **`parse_translation_output`:** valid JSON; fenced JSON; extra id; missing id; duplicate id; broken placeholder; non-JSON → each gives the right `InvalidOutput` reason.
- [ ] **FakeEngine:** every mode; latency with a fake clock.
- [ ] **Contract suite:** passes for `fake`, `claude-subscription` (mocked) and `anthropic-api` (mocked). This covers success, `RateLimited` with `retry_after`, `AuthRequired`, `EngineUnavailable`, `InvalidOutput`, cancellation propagation and the credential guard.
- [ ] **ClaudeSubscriptionEngine (unit, mocked SDK):**
  - the options passed to the SDK contain no tools, a single turn, our system prompt, an isolated cwd and no setting sources (assert on the captured options)
  - `health()` gives `not_installed` when `which` returns None, and `auth_required` from an auth error
  - the semaphore bounds concurrency
  - cancellation terminates the process
- [ ] **AnthropicApiEngine (unit, mocked client):** the request includes the cache-control system prompt, the model and the output schema; usage mapping; refusal handling.
- [ ] **Registry:** lists the three engines with their metadata; an unknown id raises.
- [ ] **Live (opt-in):** `test_live_claude_subscription_smoke` and `test_live_anthropic_api_smoke`.

## Deliverables

- `engines/**`
- `tests/contract/**`
- unit tests
- `claude-agent-sdk` and `anthropic` added as runtime dependencies

## Definition of Done
- [ ] Global [Definition of Done](README.md#definition-of-done)
- [ ] A short manual check is recorded in *Notes* below: `obt doctor` (or a small script) shows the real `claude-subscription` health on the developer machine.
- [ ] Architecture §5 is updated with the real SDK option names used.

## Kick-off prompt
> Implement epic E03 described in `docs/epics/E03-engines.md`. Read ADR 0002 and `docs/architecture.md` §5 first, then check the current claude-agent-sdk and anthropic SDK docs for exact option names. Build the protocol, errors and output parser, then FakeEngine and the contract suite, and only then the two Claude engines against mocks. Never read credential files. Live tests stay opt-in.

## Notes / follow-ups
-
