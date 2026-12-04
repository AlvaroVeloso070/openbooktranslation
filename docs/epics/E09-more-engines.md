# E09: More engines (Codex CLI, Gemini CLI, Ollama)

**Status:** Not started · **Depends on:** E03 · **MVP:** no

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
- [ ] **`run_cli`:** streams lines from a fake script (a Python stub in `tests/fixtures/bin/`); timeout kills the process group; cancel kills it; non-zero exit is reported with stderr.
- [ ] **Contract suite** passes for `codex-cli` and `gemini-cli` (driven by stub executables that emit recorded JSONL), and for `ollama` (mocked HTTP transport).
- [ ] **Credential guard:** no access to `~/.codex`, `~/.gemini` or `~/.claude` during any engine test.
- [ ] **Health:** not installed; not authenticated (stub output); ok.
- [ ] **Live (opt-in):** one smoke test per engine, each behind `OBT_LIVE_TESTS=1` plus a per-engine env flag.

## Deliverables

- the three engines, the helper, stub executables and recorded fixtures
- registry entries, with UI hints (they appear automatically in Configure)
- tests

## Definition of Done
- [ ] Global [Definition of Done](README.md#definition-of-done)
- [ ] The README's "engines" list and ADR 0002's vendor notes are updated. If a vendor's terms forbid this kind of use, **do not ship that engine**; record why in Notes.

## Kick-off prompt
> Implement epic E09 described in `docs/epics/E09-more-engines.md`. Re-read ADR 0002 and check each vendor's current terms and CLI docs before coding. Build the subprocess helper with stub executables first, then each engine against the contract suite. Never read vendor credential files.

## Notes / follow-ups
-
