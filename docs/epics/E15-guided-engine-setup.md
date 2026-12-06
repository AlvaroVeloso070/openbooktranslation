# E15: Guided engine setup and first-run assistant

**Status:** In progress (every story done; the clean-machine demonstration and the opt-in live test on a VM are open) · **Depends on:** E09, E13 (E15-1 can start right away; E14 needs it) · **MVP:** no

## Goal

A user who has never opened a terminal can get a working engine: the app finds tools wherever their official installers put them, installs a missing tool with the vendor's official installer after showing the exact command, opens a terminal for the vendor's own sign-in, and walks a first-time user through all of it in a short assistant.

## Context

- [ADR 0002](../adr/0002-llm-engines-via-user-owned-cli-no-credentials.md): engines through the user's own tools, never their credentials
- [ADR 0012](../adr/0012-guided-engine-setup.md): guided installation and sign-in (amends 0002)
- [ADR 0011](../adr/0011-opt-in-update-check.md): the update question the assistant asks
- [architecture.md §5](../architecture.md#5-engines): engines, health checks, `subprocess_cli`
- Today: `engines/claude_subscription.py`, `engines/codex_cli.py` and `engines/gemini_cli.py` use `shutil.which`; hints are text (`INSTALL_HINT`, `LOGIN_HINT`); `web/src/features/settings/panels/EnginesPanel.tsx` shows status and hints; there is no onboarding.

## Scope

**In:**
- tool lookup outside `PATH` and a per-engine `cli_path` setting
- install recipes per engine and OS, a runner, and the API and CLI around them
- "Sign in" through a terminal window
- pulling an Ollama model from the UI
- the first-run assistant and the shared setup actions in Settings → Engines

**Out:**
- the launcher, shortcuts and self-update (E14)
- using the SDK's bundled `claude` (rejected in ADR 0012)
- updating the engine tools themselves (their own mechanisms)

## Stories

### E15-1 Find tools outside `PATH`
**Status:** Done (2026-12-05)

As a user who started the app from an icon, I want an installed engine to be found, so that it does not show as *Not installed*.

**Acceptance criteria**
- New module `engines/locate.py`:
  - `find_cli(name, override=None, *, which=shutil.which, platform=…, home=…, env=…)` looks in this order: the override (`engines.<id>.cli_path` in `settings.yaml`), `which`, then fixed standard locations per OS. Examples: `~/.local/bin`, `~/.claude/local`, `/opt/homebrew/bin`, `/usr/local/bin`, npm's global prefix (`~/.npm-global/bin`, `%APPDATA%\npm`), `%LOCALAPPDATA%\Programs\…`, Ollama's default folders.
  - `child_env(tool_path)` returns the environment for a child process, with the tool's folder and the folder of `node` (when found the same way) prepended to `PATH`.
- `claude_subscription`, `codex_cli`, `gemini_cli` and `cli.py::doctor` use it. The `which=` injection used by the tests still works.
- `pipeline/jobs.py::default_engine_factory` passes the configured `cli_path` to the engine; the settings API and the Engines panel accept an optional path ("Use a different location…").
- `obt doctor` prints the resolved path and where it was found (`settings`, `PATH`, `standard location`).

### E15-2 Install recipes
**Status:** Done (2026-12-05)

As a maintainer, I want install methods to be data, so that fixing a vendor change is a one-line edit.

**Acceptance criteria**
- `engines/install/recipes.py`: `InstallRecipe` (pydantic) with:
  - `id`, `engine_id`, `os` (`linux`, `macos`, `windows`), `method` (`script`, `winget`, `brew`, `npm`)
  - `argv` (a list; a vendor one-liner is `["bash", "-c", "<documented command>"]` or `["powershell", "-NoProfile", "-Command", "<documented command>"]`)
  - `requires` (tools that must exist first, for example `npm`, `brew`, `winget`)
  - `mode` (`background`: output streamed to the UI; `terminal`: needs `sudo` or interaction)
  - `source_url` (the vendor page that documents the command)
- `engines/install/plan.py::plan_install(engine_id, platform, which)` is pure. It returns the first recipe whose prerequisites are met, or the prerequisite's own recipe first (for example Node.js before the Gemini CLI), or "manual" with the documentation link when nothing applies.
- Table, **checked against the vendors' documentation on 2026-12-05** (sources and corrections in `recipes.py` and the notes below):

  | Engine | macOS | Linux | Windows |
  |---|---|---|---|
  | `claude-subscription` | `curl -fsSL https://claude.ai/install.sh \| bash`; alt. `brew install --cask claude-code` | same script | `irm https://claude.ai/install.ps1 \| iex`; alt. `winget install Anthropic.ClaudeCode` (terminal) |
  | `codex-cli` | `curl -fsSL https://chatgpt.com/codex/install.sh \| sh`; alt. `brew install --cask codex`, `npm install -g @openai/codex` | same script; alt. npm | `powershell -ExecutionPolicy ByPass -c "irm https://chatgpt.com/codex/install.ps1 \| iex"`; alt. npm |
  | `gemini-cli` | `npm install -g @google/gemini-cli` (Node.js ≥ 20; prerequisite `brew install node`) | npm (Node.js by hand from nodejs.org: distributions often ship Node < 20) | npm (prerequisite `winget install OpenJS.NodeJS.LTS`, terminal) |
  | `ollama` | `curl -fsSL https://ollama.com/install.sh \| sh` (terminal: it may ask for a password) | same script (uses `sudo`: terminal mode) | `irm https://ollama.com/install.ps1 \| iex` (silent, per user) |
  | `anthropic-api` | nothing to install (API key field) | | |

- Known risks to handle: the Homebrew `gemini-cli` formula is deprecated (removal planned for 2026-12-18), so npm is the method; the `winget` Codex package may lag behind the vendor's releases.

### E15-3 Run an installer
**Status:** Done (2026-12-05)

As a user, I want to click **Install** and see it happen, so that I know what the app is doing on my computer.

**Acceptance criteria**
- `engines/install/runner.py` runs a `background` recipe as a child process (no shell beyond the vendor's documented one-liner), streams its output lines, allows cancel, enforces a 15-minute timeout and only one install at a time. It does not run with elevated rights; `terminal` recipes go through E15-4's terminal opener instead.
- Routes (new router `server/routers/engine_setup.py`):
  - `GET /api/engines/{id}/install-plan` → the chosen recipe (`id`, command as text, `method`, `mode`, `requires`, `source_url`) or `manual`.
  - `POST /api/engines/{id}/install` with `{"recipe_id": …}` → 202 with an install id; 409 `install_running` when one runs.
  - `GET /api/engines/{id}/install/events` → SSE (`line`, `finished` with exit code), reusing `server/sse.py`.
  - `DELETE /api/engines/{id}/install` → cancel.
- These routes and E15-4's `login` route require an `Origin` header equal to the app's origin (ADR 0012 decision 2): a request without one gets 403 `forbidden_origin`, unlike the rest of the API. A `recipe_id` that is not the current plan's gets 409 `plan_changed`.
- When an install finishes, the engine's cached health (`server/health.py::HealthCache`) is dropped and the tool is located again.
- `obt engines install <id> [--yes]` does the same from the terminal, printing the command and asking first.

### E15-4 Sign in through a terminal window
**Status:** Done (2026-12-05; the UI polling with E15-6)

As a user, I want a **Sign in** button, so that I do not have to find a terminal and the right command myself.

**Acceptance criteria**
- `engines/install/terminal.py::open_terminal(argv, *, platform, which)`:
  - **Windows:** Windows Terminal (`wt`) if present, else `cmd /c start "" cmd /k …`.
  - **macOS:** `osascript` telling Terminal.app to `do script`.
  - **Linux:** the first available of `x-terminal-emulator`, `ptyxis`, `gnome-terminal`, `konsole`, `xfce4-terminal`, `kgx`, `xterm`, each with its own "run this command" flag. With none, the result is "copy this command".
- `POST /api/engines/{id}/login` opens the vendor's login command (`claude`, where the user types `/login`; `codex login`; `gemini`) with the resolved tool path. It returns `{opened: bool, command}`. The app never reads the terminal's output and never types into it.
- `terminal` mode install recipes (E15-3) use the same opener.
- The UI then re-checks `GET /api/engines/{id}/health` every 5 seconds for up to 10 minutes, showing "Waiting for you to sign in…", and stops on `ok` or on cancel.
- `obt engines login <id>` prints the command and, with `--open`, opens the terminal.

### E15-5 Ollama model download
**Status:** Done (2026-12-05; the UI with E15-6)

As a user of Ollama, I want to download a model from the app, so that I do not need `ollama pull`.

**Acceptance criteria**
- `engines/ollama.py` gains `pull_model(name)` using Ollama's HTTP API (`POST /api/pull`, streamed progress). The engine still never calls the `ollama` binary.
- `POST /api/engines/ollama/models/pull` with `{"name": …}` plus SSE progress (same stricter `Origin` rule). The Engines panel and the assistant offer a recommended small model by default.

### E15-6 First-run assistant and setup actions
**Status:** Done (2026-12-05)

As a first-time user, I want the app to walk me through getting an engine ready, so that I can translate my first book without reading the guide.

**Acceptance criteria**
- `settings.yaml` gets `onboarding_completed: bool` (default `false`; set it to `true` when an existing install already has a working default engine or projects, so upgrading users are not interrupted). It is exposed through `/api/settings`.
- `web/src/features/onboarding/` shows a dialog on first start with these steps:
  1. **Welcome:** what the app does; translations use the user's own AI plan.
  2. **Which AI do you already use?** Cards with live status: Claude Pro/Max → `claude-subscription`; ChatGPT → `codex-cli`; Google account → `gemini-cli`; free and offline → `ollama`; an Anthropic API key → `anthropic-api`. Engines already *Ready* are marked and preselected.
  3. **Install** (when not installed): the consent dialog shows the exact command, the vendor and the source link, then a live log; a `terminal` recipe says a window will open.
  4. **Sign in** (when `auth_required`): the **Open sign-in window** button, short vendor-specific instructions, "Waiting for you to sign in…", **Check again**. For `anthropic-api`, the existing key field. For Ollama, the model download.
  5. **Updates** (ADR 0011): "Check for updates automatically?" Yes / No, stored in `updates.auto`.
  6. **Done:** set as default engine; link to import a first book.
  - Every step can be skipped; the assistant can be reopened from Settings → Engines and the command palette.
- A shared component `EngineSetupActions` (Install, Sign in, Check again, Show command, Use a different location…) is used by the assistant and by each card in `EnginesPanel.tsx`. The *Not installed* and *Needs sign-in* states always offer the matching action.
- Every string is English (UI i18n comes later); accessible names and keyboard flow are axe-clean in both themes, as in E13.
- `pnpm -C web gen:api` after the API changes.

## Required tests
- [x] `locate.find_cli` per OS with a fake file system: override first, then `PATH`, then each standard location; a non-executable file is skipped; `child_env` prepends the tool's and `node`'s folders.
- [x] Engines use `locate`: a tool present only in a standard location is `ok`/`auth_required`, not `not_installed` (existing engine tests extended).
- [x] `plan_install` for every engine × OS × prerequisite combination in the table, including "prerequisite first" and "manual".
- [x] Recipe hygiene: every recipe has a `https` `source_url` and a non-empty `argv`; one-liners are only in `bash -c`/`powershell -Command` form; nothing contains `sudo` in `background` mode.
- [x] Runner with fake commands (`python -c` printing lines and exiting with codes): streamed lines, exit code, timeout, cancel, the one-at-a-time rule.
- [x] `open_terminal` builds the right argv for each OS and terminal (subprocess mocked) and falls back to "copy this command".
- [x] API: install, login and pull routes refuse a missing or foreign `Origin` (403) and a stale `recipe_id` (409); a finished install drops the cached health.
- [x] **Credential guard:** `tests/credential_guard.py` runs over the new modules; the login route never captures the terminal's output; no new code reads `~/.claude`, `~/.codex` or `~/.gemini`.
- [x] Ollama `pull_model` with a mocked HTTP stream: progress, error, Ollama not running.
- [x] `onboarding_completed` defaults and the upgrade rule (existing projects or a working engine → `true`).
- [x] Vitest: each assistant step and state; `EngineSetupActions` in the Engines panel; polling stops on `ok` and on cancel.
- [x] Playwright (`--engine-override fake`, plus a fake recipe that only exists in fake mode): first start shows the assistant; install log streams; sign-in waits then turns *Ready*; the updates answer is saved; the assistant does not reappear.
- [ ] Opt-in `-m live`: install and detect one real tool on a throwaway VM (not in default CI).

## Deliverables

- `engines/locate.py`, `engines/install/` (`recipes.py`, `plan.py`, `runner.py`, `terminal.py`), `server/routers/engine_setup.py`
- changes to the CLI engines, `ollama.py`, `pipeline/jobs.py`, `cli.py` (`obt engines install|login`, `doctor`), settings
- `web/src/features/onboarding/`, `EngineSetupActions`, Engines panel changes, regenerated API types
- tests; user guide (engine sections lead with the buttons, commands stay as the fallback), architecture §5 and §7, CHANGELOG

## Definition of Done
- [x] Global [Definition of Done](README.md#definition-of-done) (screenshots of the assistant: see the notes)
- [x] Every install command in `recipes.py` checked against the vendor's documentation, with the date recorded.
- [ ] Demonstrated on clean machines: from a fresh install (E14), the assistant installs and signs in to Claude on Linux, macOS and Windows; Ollama with a pulled model on at least one OS; an app started from the menu icon finds a tool installed in a standard location.

## Kick-off prompt
> Implement epic E15 described in `docs/epics/E15-guided-engine-setup.md`, following ADR 0012 and keeping ADR 0002's rules. Start with E15-1 (tool lookup outside PATH), then the recipes, runner, terminal opener, API and the first-run assistant, with the tests listed in *Required tests*.

## Notes / follow-ups
- E15-1 decisions: the setting is `engines.<id>.cli_path` in `settings.yaml` (only engines with a `cli_name` in the registry accept one; an absolute path, `~` expanded), exposed as `engines` in `GET/PUT /api/settings` and merged by engine id. It may name the executable or its folder; one that is neither is skipped and the lookup goes on (`obt doctor` reports it). The server's health checks and every job read it at use time, and a change drops the engine's cached health. Tests point the standard locations at an empty tree (`tests/conftest.py`), so the suite never finds the developer's own tools outside `PATH`.
- E15-2 to E15-5 decisions (2026-12-05):
  - **Corrections to the initial table** after checking the vendors' pages: Ollama documents neither Homebrew (the cask is now the community `ollama-app`) nor WinGet, so macOS uses Ollama's script (terminal mode: it may ask for a password for the `/usr/local/bin` link) and Windows its PowerShell script (`irm https://ollama.com/install.ps1 | iex`, a silent per-user install); OpenAI documents no WinGet package for Codex, so Windows uses its PowerShell installer, then npm. The Linux Node.js prerequisite is not automated: distributions often ship Node < 20 and a system npm needs `sudo` for `-g`, so the plan answers `manual` with https://nodejs.org/en/download.
  - `winget` recipes are `terminal` mode: winget may ask to accept its source agreements, which would hang in the background. Background installers run with stdin closed, so any prompt fails fast instead.
  - The plan's `which` is `locate.find_cli`, so a requirement installed in a standard folder (npm right after Node.js) counts; the runner resolves `argv[0]` the same way and runs with `child_env`.
  - A normal installer exit does not kill its process group (installers may start services such as the Ollama server); cancel and the timeout do (`killpg`, `taskkill /F /T` on Windows, inside `runner.py`).
  - The stricter `Origin` rule is a FastAPI dependency (`security.require_app_origin`) on the write routes only (install, cancel, login, pull, cancel pull); the plan, status and SSE reads keep the usual rules since a same-origin `EventSource` sends no `Origin`. The login route takes no body.
  - Extra routes for the UI: `GET /api/engines/{id}/install` (latest install, to reattach), `GET /api/engines/ollama/models/recommended` and `GET`/`DELETE /api/engines/ollama/models/pull`. Progress of a model download is thinned to a status change or two events a second.
  - Fake mode (`--engine-override fake`, `server/fake_setup.py`) gives the E15-6 Playwright specs a full flow: `fake.<engine>` recipes (the server's Python prints six lines), simulated health (`not_installed` → `auth_required`/Ollama `error` → `ok`), a sign-in that opens nothing (`terminal: "fake"`) and a simulated model download. It is built only for that override; the CLI never uses it.
  - The test suite refuses to start any installer but its own `python -c` fakes, to open a real terminal, or to run `obt engines install`'s foreground installer (`tests/conftest.py`).
  - Recommended Ollama model: `gemma4:e4b` (about 6.6 GB, 128K context) since 0.1.1, after it translated and analysed a whole book live; it was `gemma3:4b` (about 3.4 GB) before. Settings → Engines also downloads any other model by name. Revisit when a small translation-tuned model fits the JSON output contract.
- E15-6 decisions (2026-12-05):
  - **Upgrade rule:** `onboarding_completed` is only written by the assistant (finished or closed). Without a value in `settings.yaml` it counts as `true` when the install is already in use: `settings.yaml` names a `default_engine`, or `projects/` holds a project (a folder with its `project.sqlite`; the hidden staging and trash folders do not count). A *working* default engine is not required, since telling would need a health check at load time (a request with the user's plan for `claude-subscription`); a configured one is the signal. `PUT /api/settings` with `onboarding_completed: null` removes the value again.
  - **Sign-in polling:** `GET /api/engines/{id}/health?fresh=true` skips the server's 30-second cache, otherwise a 5-second poll would only see a new answer every 30 seconds. Concurrent checks of an engine still share one probe. The wait lives in the component (`useSignIn`): it stops on `ok`, on Cancel, after 10 minutes, or when the step or card goes away. A probe while the user is not signed in yet spends nothing; the first successful one ends the wait.
  - **Actions per state** (`EngineSetupActions`): *Not checked* → Check now; *Not installed* → **Install…** (the consent in a dialog: the exact `command`, the vendor, the documentation link, a terminal-mode note; then the live log with Cancel; a prerequisite's success fetches the plan again; a manual plan links to the vendor's instructions); *Needs sign-in* (Claude, Codex, Gemini) → the sign-in, which stays on the card and says "Signed in" once ready; Ollama's `error` → the model download (or "Ollama is not running"); every state but *Ready* → **Show command**, which holds the vendor's `documented_command` and the registry's `setup_hint` (or the health hint): the text that used to be always visible is now the fallback. The Anthropic API card keeps its key field.
  - **The assistant** (`features/onboarding/`): steps that do not apply are passed over (Install only for *Not installed*, Sign in for any other status but *Ready*, Updates only while `updates.auto` is `null`); a footer button reads **Continue** once the step's goal is reached and **Skip this step** before; **Back** returns. The ready engine preselected is the default engine if ready, else the first ready card. **Finish** sets `onboarding_completed` and, unless switched off, the engine as `default_engine` with its default model (for Ollama, the model just downloaded); closing (✕, Escape, **Not now**) sets `onboarding_completed` only. Clicking outside does not close it. The update answer is saved when given; About keeps asking while there is none (an install from before the assistant, or a skipped question) and otherwise shows its switch.
  - **Fake mode** also answers `anthropic-api`'s health from whether a key is set (environment or keychain), without the API, so the e2e assistant's status cards make no network request.
  - **E2E:** the main and rate-limit servers start with `onboarding_completed: true` in `settings.yaml`; `onboarding.spec.ts` has a server of its own on a fresh data directory, and its three specs share its simulated state (Claude installed and signed in, then Ollama with a model, then Codex). axe runs on every step in Graphite and Paper; the dark run covers the Claude flow, the light runs the Ollama download and the Codex sign-in.
  - The user-guide screenshots were not regenerated: the opt-in screenshot spec (`screenshots.spec.ts`) captures the main screens on the main server, where the assistant stays closed. Add the assistant (and the new Engines card) to it when the guide gets images of them.
- E15-1 leaves the setup hints of the registry (`setup_hint`) as text; E15-6 moves them behind **Show command**.
- The Gemini CLI's distribution is changing (Homebrew formula deprecated); revisit the `gemini-cli` engine and its recipe when Google settles on a successor.
- A private Node.js runtime for npm-based CLIs was rejected (ADR 0012); revisit if installing Node through the OS package manager proves to be a common failure.
