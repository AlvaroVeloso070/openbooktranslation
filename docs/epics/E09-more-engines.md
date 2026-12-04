# E09: More engines (Codex CLI, Gemini CLI, Ollama)

**Status:** Done · **Depends on:** E03 · **MVP:** no

## Goal

Let users translate with other subscriptions and with local models, under the same rules as the Claude engines: the vendor's own tool handles authentication, and we never touch credentials. Every new engine passes the contract suite.

## Context

- [ADR 0002](../adr/0002-llm-engines-via-user-owned-cli-no-credentials.md): the rules apply to every vendor
- [architecture.md §5](../architecture.md#5-engines), [testing.md: contract suite](../testing.md#the-engine-contract-suite)
- Vendor docs, to be checked at implementation time:
  - [Codex non-interactive mode](https://developers.openai.com/codex/noninteractive)
  - [Gemini CLI headless mode](https://geminicli.com/docs/cli/headless/)
  - Ollama REST API

## Scope

**In:**
- `engines/codex_cli.py`, `engines/gemini_cli.py`, `engines/ollama.py`
- a shared subprocess helper (spawn, stream JSONL, timeouts, kill on cancel)
- registry metadata and setup hints

**Out:**
- Hosted proxies
- Anything that needs us to store tokens

## Stories

### E09-1 Subprocess engine helper
As a maintainer, I want one robust way to drive CLI engines, so that vendor adapters stay small.

**Acceptance criteria**
- `run_cli(args, stdin, timeout, cwd)` is async:
  - streams stdout lines (JSONL), captures stderr
  - enforces the timeout
  - kills the process group on cancel or timeout
  - runs in an isolated temp cwd
- No shell interpolation; arguments are passed as a list.

### E09-2 Codex CLI engine
As a ChatGPT subscriber, I want to use my plan through the official Codex CLI.

**Acceptance criteria**
- Calls `codex exec` with JSON output and a prompt asking for our JSON contract. Runs in non-interactive mode with no tool or sandbox permissions beyond what a text task needs; check the flags in the docs.
- `health()`: binary on PATH; auth state taken only from the CLI's own status output or a probe, **never by reading `~/.codex/auth.json`**.
- Errors are mapped to our types, usage limits included.

### E09-3 Gemini CLI engine
As a Google AI subscriber, I want to use the Gemini CLI.

**Acceptance criteria**
- Calls `gemini -p` with `--output-format json` or `stream-json`. Parses the final `result` event and reads usage statistics when present.
- Health and error mapping follow the same rules. No credential file access.

### E09-4 Ollama engine
As a privacy-focused user, I want to translate with local models.

**Acceptance criteria**
- HTTP to `OLLAMA_HOST` (default `http://127.0.0.1:11434`), using JSON mode or a format schema where available.
- `health()` lists the installed models; a missing model gives a hint (`ollama pull <model>`).
- The default network guard still blocks real calls in tests; use a mocked transport.

## Required tests
- [x] **`run_cli`:** streams lines from a fake script (a Python stub in `tests/fixtures/bin/`); timeout kills the process group; cancel kills it; non-zero exit is reported with stderr.
- [x] **Contract suite** passes for `codex-cli` and `gemini-cli` (driven by stub executables that emit recorded JSONL), and for `ollama` (mocked HTTP transport).
- [x] **Credential guard:** no access to `~/.codex`, `~/.gemini` or `~/.claude` during any engine test.
- [x] **Health:** not installed; not authenticated (stub output); ok.
- [x] **Live (opt-in):** one smoke test per engine, each behind `OBT_LIVE_TESTS=1` plus a per-engine env flag (`OBT_LIVE_CODEX`, `OBT_LIVE_GEMINI`, `OBT_LIVE_OLLAMA`). Written, but not run: see the manual check below.

## Deliverables

- the three engines, the helper, stub executables and recorded fixtures
- registry entries, with UI hints (they appear automatically in Configure)
- tests

## Definition of Done
- [x] Global [Definition of Done](README.md#definition-of-done)
- [x] The README's "engines" list and ADR 0002's vendor notes are updated. If a vendor's terms forbid this kind of use, **do not ship that engine**; record why in Notes.

## Kick-off prompt
> Implement epic E09 described in `docs/epics/E09-more-engines.md`. Re-read ADR 0002 and check each vendor's current terms and CLI docs before coding. Build the subprocess helper with stub executables first, then each engine against the contract suite. Never read vendor credential files.

## Notes / follow-ups

- [ ] **Manual real-engine check (pending, for the developer).** The implementing session was not allowed to run the real `codex`, `gemini` or `ollama`, so every engine is only verified against stub executables built from the vendors' documented event shapes and a mocked HTTP transport. To check them for real (each spends a tiny request; Ollama is local):
  `OBT_LIVE_TESTS=1 OBT_LIVE_CODEX=1 OBT_LIVE_GEMINI=1 OBT_LIVE_OLLAMA=1 OBT_LIVE_OLLAMA_MODEL=gemma3 uv run pytest -m live tests/contract/test_live_smoke.py`
  and `uv run obt doctor`. Then translate the `public-domain-short` fixture with `--engine codex-cli --model default`, `--engine gemini-cli --model auto` and `--engine ollama --model <installed model>`. Things to confirm on real runs: the JSONL event shapes, the wording of usage-limit/auth errors (the regexes in `codex_cli.py` and `gemini_cli.py`), that `-c web_search="disabled"` and the Gemini workspace settings (`tools.core: []`) are accepted by current releases, and that Codex honours `--output-schema` with a ChatGPT sign-in.
- **Vendor docs and terms (checked 2026-12-04).** Codex: [non-interactive mode](https://developers.openai.com/codex/noninteractive), the CLI reference and the sample `config.toml` (flags and `-c` keys used here are all listed there). Gemini CLI: [headless mode](https://geminicli.com/docs/cli/headless/), the CLI and configuration references, the system-prompt override page and the stream-json types in the CLI's source (`packages/core/src/output/types.ts`). Ollama: [`/api/chat`](https://docs.ollama.com/api/chat) and [`/api/tags`](https://docs.ollama.com/api/tags). None of the terms we found forbid this use; the findings are in [ADR 0002](../adr/0002-llm-engines-via-user-owned-cli-no-credentials.md#vendor-notes-e09-checked-2026-12-04). **Not verified:** an explicit OpenAI statement on third-party local tools driving `codex exec` with a ChatGPT sign-in (none found either way), the exact text of Codex/Gemini usage-limit and auth errors, and the Gemini CLI's exit status 41 for auth errors (taken from its source conventions, also matched by message text).
- **Gemini CLI and Google AI subscriptions.** Since 18 June 2026 the Gemini CLI no longer serves Google AI Pro/Ultra or free personal sign-ins; Google moved those users to the **Antigravity CLI** (`agy`). The `gemini-cli` engine therefore targets paid Gemini API keys and Code Assist Standard/Enterprise licenses, and is registered with `subscription_based=False` (the UI says "Pay per use"). Story E09-3's "Google AI subscriber" can only be served by a future Antigravity engine. **Follow-up:** check whether the Antigravity CLI has a documented headless/JSON mode and terms that allow this use; if so, add an `antigravity-cli` engine on `run_cli`.
- **Decisions and deviations:**
  - `run_cli` lives in `engines/subprocess_cli.py` with keyword arguments (`stdin`, `timeout`, `cwd`, plus `env` and an `on_line` callback). A non-zero exit is returned, not raised; timeouts raise `CliTimeout` and a missing executable `CliNotFound` (both `EngineUnavailable`). The child starts in its own session and the whole group gets `SIGKILL` on timeout, cancellation, a failing callback, and after a normal exit (leftover helpers).
  - **Models.** `pipeline.yaml` defaults to `claude-opus-5-5`, and switching engines keeps it. The new engines treat a `claude-*` id, `default` or `auto` as "the tool's default" (`vendor_model()` in `engines/base.py`), instead of sending a Claude id to another vendor. Ollama has no default model: it uses its `default_model` option if given, otherwise the chunk fails with a hint to set an installed model. (The `model` field cannot be empty, so the hints say `default`/`auto`.)
  - **Codex** gets our system prompt inside the stdin prompt (`<instructions>…</instructions>`), not through `model_instructions_file` (which replaces Codex's base instructions and might not be accepted by the ChatGPT backend for every model) or `developer_instructions` (command-line length, visible in `ps`). `--output-schema` is used for `translate` only. `approval_policy` is left at the CLI default (organisations can forbid `never` through `requirements.toml`); the read-only sandbox and the empty directory already keep the run harmless.
  - **Gemini** has no flag to disable tools or set a system prompt, so the engine writes workspace settings (`.gemini/settings.json`, trusted with `GEMINI_CLI_TRUST_WORKSPACE`) and points `GEMINI_SYSTEM_MD` at our system prompt, all inside the temporary directory. It does not override the system settings file (`GEMINI_CLI_SYSTEM_SETTINGS_PATH`), so an administrator's settings still apply. Gemini's chat recording under `~/.gemini/tmp/` could not be switched off through a documented setting; it follows the user's own retention settings.
  - **Health:** `codex-cli` uses `codex login status` (exit status only; its text can show a masked API key and is not kept), so the check spends nothing. `gemini-cli` has no status command and sends one tiny probe (`flash-lite`), like `claude-subscription`. `ollama` lists `/api/tags`; "not reachable" is reported as `not_installed` with an install/start hint.
  - **Ollama** uses `httpx2` (pydantic's fork of httpx, BSD-3, already installed through `anthropic`), now a direct dependency. `trust_env=False` keeps local traffic away from environment proxies. `num_ctx` defaults to 16384. A missing model (404) is an `EngineError` (the chunk fails) with an `ollama pull` hint, not a pause.
  - **UI:** the Configure form only gained id-based touches: Ollama is labelled "Runs on your computer", the check note says what each check costs (only `claude-subscription` and `gemini-cli` send a request), and the model suggestions follow the engine (`default` for Codex; `auto`, `pro`, `flash`, `flash-lite` for Gemini; none for Ollama).
  - Tests that listed the registered engines (`tests/unit/engines/test_registry.py`, `tests/api/test_app.py`, `tests/unit/test_cli.py`) now list the three new ones; the registry tests used `ollama` as an example of an *unknown* id and now use `mistral-cli`.
- **Follow-ups:**
  - Expose a per-engine default model and model list through `/api/engines` (e.g. Ollama's installed models from `/api/tags`), so the UI can offer real choices and switching engines can reset the model; today the suggestions are hard-coded by engine id in `ConfigForm.svelte`.
  - The pipeline pauses only on `RateLimited`/`AuthRequired`. An unreachable Ollama or a missing model fails every chunk of the job; consider pausing on `EngineUnavailable` that repeats for every chunk (affects every engine, so out of E09's scope).
  - `ollama` could stream (`stream: true`) to detect a stalled model sooner than the 1800 s timeout, and could expose `num_ctx`/`keep_alive` in `pipeline.yaml`.
  - The router docstring of `GET /api/engines/{id}/health` (and the generated `openapi.json`) still only mention the Claude probe; update both together when the API is next regenerated.
