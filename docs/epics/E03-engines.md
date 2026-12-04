# E03: Engine abstraction, fake and Claude engines

**Status:** Done · **Depends on:** E00 · **MVP:** yes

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
- [x] **`parse_translation_output`:** valid JSON; fenced JSON; extra id; missing id; duplicate id; broken placeholder; non-JSON → each gives the right `InvalidOutput` reason.
- [x] **FakeEngine:** every mode; latency with a fake clock.
- [x] **Contract suite:** passes for `fake`, `claude-subscription` (mocked) and `anthropic-api` (mocked). This covers success, `RateLimited` with `retry_after`, `AuthRequired`, `EngineUnavailable`, `InvalidOutput`, cancellation propagation and the credential guard.
- [x] **ClaudeSubscriptionEngine (unit, mocked SDK):**
  - the options passed to the SDK contain no tools, a single turn, our system prompt, an isolated cwd and no setting sources (assert on the captured options)
  - `health()` gives `not_installed` when `which` returns None, and `auth_required` from an auth error
  - the semaphore bounds concurrency
  - cancellation terminates the process
- [x] **AnthropicApiEngine (unit, mocked client):** the request includes the cache-control system prompt, the model and the output schema; usage mapping; refusal handling.
- [x] **Registry:** lists the three engines with their metadata; an unknown id raises.
- [x] **Live (opt-in):** `test_live_claude_subscription_smoke` and `test_live_anthropic_api_smoke`.

## Deliverables

- `engines/**`
- `tests/contract/**`
- unit tests
- `claude-agent-sdk` and `anthropic` added as runtime dependencies

## Definition of Done
- [x] Global [Definition of Done](README.md#definition-of-done)
- [ ] (pending, see *Notes*) A short manual check is recorded in *Notes* below: `obt doctor` (or a small script) shows the real `claude-subscription` health on the developer machine.
- [x] Architecture §5 is updated with the real SDK option names used.

## Kick-off prompt
> Implement epic E03 described in `docs/epics/E03-engines.md`. Read ADR 0002 and `docs/architecture.md` §5 first, then check the current claude-agent-sdk and anthropic SDK docs for exact option names. Build the protocol, errors and output parser, then FakeEngine and the contract suite, and only then the two Claude engines against mocks. Never read credential files. Live tests stay opt-in.

## Notes / follow-ups

- **Manual health check (pending, for the developer).** The implementing session was not allowed to invoke the `claude` CLI or make LLM calls, so the real probe was not run. `claude` is on PATH on the developer machine (`~/.local/bin/claude`), so `health()` goes past `not_installed` to the probe. To record the check, run (it spends one tiny `claude-haiku-5-5` turn):
  `uv run python -c "import asyncio; from openbooktranslation.engines import create_engine; print(asyncio.run(create_engine('claude-subscription').health()))"`
  then tick the DoD item above with the output. Wiring engine health into `obt doctor` is left to E04/E05 (the doctor command still only checks that `claude` is on PATH).
- **Deviations / decisions taken in E03:**
  - `claude-agent-sdk` (0.2.x) bundles its own copy of the CLI and prefers it. We pass `cli_path` = the `claude` found on PATH, so the engine drives the user's own installed binary (ADR 0002) and `not_installed` matches what the user sees.
  - Extra isolation beyond the epic's list: `permission_mode="dontAsk"`, `strict_mcp_config=True`, `verbatim_prompts=True`, env `CLAUDE_CODE_DISABLE_CLAUDE_MDS` / `CLAUDE_CODE_DISABLE_AUTO_MEMORY` / `CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC`, and CLI flags `--no-session-persistence` (book text is not written to `~/.claude` transcripts) and `--disable-slash-commands`. `client_app` identifies the app in the User-Agent. All names were checked against the installed SDK source and the bundled CLI.
  - `claude-subscription` reports `structured_output=False`: the SDK's `output_format` works through a synthetic tool and extra turns, which conflicts with "no tools, single turn". Its output is parsed and validated instead.
  - `claude-subscription` `health()` maps a hit usage limit to `error` (signed in, but limited), with the reset time in the message. The `health()` probe uses `claude-haiku-5-5` at effort `low`.
  - `anthropic-api` uses `client.beta.messages.stream` so it can enable the server-side refusal fallback (`fallbacks="default"`, beta `server-side-fallback-2026-07-01`) for the models that support it (Fable 5.x, Opus 5/5.5, Sonnet 5.5); `refusal_fallback=False` turns it off. A refusal of the whole chain still raises `ContentRefused` (an `EngineError` with `category`). `health()` uses `client.models.retrieve(model)`, which spends no tokens. Default concurrency is 4 (subscription: 1).
  - New error `ContentRefused(category)` (subclass of `EngineError`) and `InvalidOutputReason` values `truncated` (hit `max_tokens`) and `no_output`.
  - `complete_json` takes optional keyword `model` and `effort`; engines fall back to their `default_model` (`claude-opus-5-5`).
  - `render_user_message()` puts a short fixed output instruction before the chunk JSON (`{"context": [...], "blocks": [...]}`) so every engine shares one I/O contract; E04's prompt templates own everything else (`req.system`).
  - The engine layer does not depend on E01: placeholder checks use a minimal validator in `engines/output.py` (`check_placeholders`: same multiset, proper nesting, no unknown numbers, malformed brackets).
  - Runtime deps added: `claude-agent-sdk` (MIT) and `anthropic` (MIT). They pull in `mcp`, `httpx2`, `jsonschema`, `opentelemetry-api` (API only, no exporter) and others; the license test passes.
- **Follow-ups for later epics:**
  - E01 merge: make `engines.output.check_placeholders` delegate to `openbooktranslation.placeholders.validate` (keep the `InvalidOutputReason.PLACEHOLDERS` reason and the tests in `tests/unit/engines/test_output.py`).
  - E04: build engines with `create_engine(config.engine.id, concurrency=config.engine.concurrency)`; map `ContentRefused` to a failed chunk (not a pause). If app-level defaults such as `default_engine` are wanted, add them to `FileSettings` (it rejects unknown keys, see the E00 notes).
  - E04: the system prompt reaches the `claude` CLI as a command-line argument (`--system-prompt`); Linux caps one argument at 128 KiB, so keep rendered system prompts (glossary included) well below that, or switch to `SystemPromptFile` if they can grow.
  - E05/E06: `/api/engines` can use `list_engines()` (display name, setup hint, capabilities) and `health()`; note that `claude-subscription` `health()` spends one tiny turn, so call it on demand, not on every page load.
