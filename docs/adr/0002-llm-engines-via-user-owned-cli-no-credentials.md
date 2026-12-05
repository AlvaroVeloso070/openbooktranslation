# ADR 0002: LLM engines through the user's own tools, never their credentials

- **Status:** Accepted; decision 3 amended by [0010](0010-api-key-in-os-keychain.md) (the API key may be saved in the OS keychain); amended by [0012](0012-guided-engine-setup.md) (the app may run official installers on an explicit click and open a terminal for the user's own sign-in)
- **Date:** 2026-12-04

## Context

Users want to translate with the LLM subscriptions they already pay for, starting with Claude. Anthropic's [Legal and compliance](https://code.claude.com/docs/en/legal-and-compliance) terms (as of December 2026) say the following.

**Third-party developers may not:**
- offer claude.ai login
- route requests through Free, Pro, Max or Ultra credentials on behalf of their users
- collect, store or intermediate claude.ai credentials or tokens

**What is allowed:**
- an end user signing in to the **unmodified Claude Code binary** with their own subscription
- the Claude Agent SDK, which runs that binary
- API keys, for developers and products

These terms changed several times during 2026.

## Decision

1. **All LLM access goes through an `Engine` adapter** (see [architecture](../architecture.md#5-engines)).
2. **The `claude-subscription` engine** uses the official `claude-agent-sdk` to drive the user's installed, unmodified `claude` binary.
   - The user signs in themselves (`claude`, then `/login`).
   - OpenBookTranslation never reads, stores, copies, logs or forwards credential files or tokens, and never automates login.
3. **The `anthropic-api` engine is first-class.** It uses the official SDK's own credential resolution (env var or `ant auth login` profile); we store nothing.
4. **The same rule applies to future vendors.** Codex CLI, Gemini CLI and others are driven through the vendor's own tool and authentication.
5. **Branding.** The product is never named or presented as "Claude Code". "Powered by Claude" is allowed.
6. **The project is local and single-user.** It must not become a hosted service that runs other people's subscriptions.
7. **Engine settings isolate the call.** No tools, a single turn, our own system prompt. The user's personal Claude configuration (memory, skills, plugins, settings) must not be loaded.

## Consequences

- We stay within the published terms for personal, local use.
- If Anthropic changes the terms, users can switch to `anthropic-api` without any other change.
- Subscription usage limits apply. Jobs must be resumable, and must pause cleanly on rate limits.
- Tests enforce the "no credential access" rule; see [testing.md](../testing.md#the-engine-contract-suite).
- The README carries a clear notice and links to the official terms.

## Vendor notes (E09, checked 2026-12-04)

- **OpenAI Codex CLI (`codex-cli`).** `codex exec` is OpenAI's documented non-interactive mode for scripts and automation, and it reuses the CLI's own saved sign-in (ChatGPT plan or API key). When signed in with ChatGPT, the ChatGPT Terms of Use apply and usage counts against the plan's Codex limits. We found no term that forbids a local tool from running the user's own, unmodified `codex` under their own sign-in; OpenAI's pricing page describes API keys as the option meant for shared automation such as CI, which this single-user local app is not. Sign-in state comes only from `codex login status` (its exit status); `~/.codex` is never opened.
- **Gemini CLI (`gemini-cli`).** Headless mode (`-p`, `--output-format json|stream-json`) is documented for scripting. Since 18 June 2026 the Gemini CLI no longer serves Google AI Pro/Ultra or free personal sign-ins (Google moved them to the Antigravity CLI); paid Gemini API keys and Gemini Code Assist Standard/Enterprise licenses keep working. The engine ships for those users; the CLI resolves `GEMINI_API_KEY` or its own sign-in itself, and `~/.gemini` is never opened. The Antigravity CLI is not supported yet.
- **Ollama (`ollama`).** A local server with a documented REST API and no credentials; the user runs it and pulls the models. Using a model is subject to that model's own license.
- Each CLI engine runs its tool as a pure text task: an empty temporary directory, no tools or a read-only sandbox, no extensions or MCP servers, none of the user's memory or instruction files, and no telemetry where the tool lets us turn it off.

## Revisit when

- Anthropic's terms for the Agent SDK or subscription use change
- a vendor ships an official, documented way for local apps to use subscription access
- OpenAI's or Google's terms for their CLIs change, or Google ships a headless mode for the Antigravity CLI
