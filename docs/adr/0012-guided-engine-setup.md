# ADR 0012: Guided installation and sign-in of engine tools

- **Status:** Accepted (amends [0002](0002-llm-engines-via-user-owned-cli-no-credentials.md); everything not mentioned here stands)
- **Date:** 2026-12-05

## Context

ADR 0002 makes every subscription engine go through the vendor's own tool (`claude`, `codex`, `gemini`, the Ollama server), installed and signed in by the user. Today the app only *tells* the user how: a hint text with the install command. For the audience of the one-line installer ([E14](../epics/E14-installer-and-updates.md)) that means opening a terminal, finding the right command for their OS, and often installing Node.js first. Most will stop there.

Two more problems make it worse:
- The tools are found with `shutil.which` only. An app started from the macOS Finder or a Linux menu gets a minimal `PATH` without `~/.local/bin`, `/opt/homebrew/bin` or npm's global prefix, so a correctly installed tool shows as *Not installed*.
- npm-installed CLIs are `#!/usr/bin/env node` scripts, which fail when `node` is not on the child's `PATH`.

## Decision

1. **The app may run the vendor's official installer, only on an explicit click.**
   - Install recipes are data in the package (`engines/install/recipes.py`): for each engine and OS, an ordered list of official methods (the vendor's install script, `winget`, Homebrew, `npm`), each with its exact command, the prerequisites it needs (`npm`, `brew`, `winget`) and its documentation URL. Only commands published in the vendor's own documentation qualify; each recipe names its source.
   - Before anything runs, the UI (or `obt engines install`) shows the exact command, the vendor and the source URL, and asks for confirmation. The CLI needs `--yes` or an interactive "y".
   - Commands run as an argument list. The one exception is a vendor's documented one-liner (`curl … | bash`, `irm … | iex`), which runs through `bash -c` or `powershell -NoProfile -Command` exactly as documented. PowerShell gets the one-liner on standard input (`-Command -`), not on its command line: Microsoft Defender blocks `powershell -Command "irm … | iex"` as a download cradle (`Trojan:Win32/Commando.C!ml`) and the installer then fails to start with "Access denied" (found in 0.1.1). The text that runs is the same.
   - A recipe that needs administrator rights or interaction (for example Ollama's Linux script, which uses `sudo`) is never run in the background: it opens a terminal window (decision 3) where the user sees and answers the prompts.
   - The app never downloads binaries itself, never verifies or patches them, and never installs from mirrors.
2. **Endpoints that run installers or open terminals are stricter than the rest of the API.** On top of the loopback bind and `Host` check, they require an `Origin` header equal to the app's own origin (requests without one are refused, unlike other routes), a JSON body, and a `recipe_id` that matches the plan the server returned. Only one install runs at a time.
3. **Sign-in stays the user's act, in the vendor's tool.** "Sign in" opens a new terminal window running the vendor's login command (`claude`, then `/login`; `codex login`; `gemini`). The app does not read the terminal's output, does not type into it, does not open a browser for the vendor's OAuth flow and does not touch any credential file. It learns the result only from the engine's existing `health()` check, which the UI repeats while it waits.
4. **Tools are located beyond `PATH`.** `engines/locate.py` resolves a tool from, in order: a `cli_path` the user set for the engine in `settings.yaml`, `shutil.which`, then a fixed list of standard install locations per OS (the vendors' default install folders, Homebrew prefixes, npm's global prefix). The directory of the resolved tool and of `node`, when found, are prepended to the child process's `PATH`. Locating a tool only checks that an executable file exists; it never reads the tool's configuration or credential folders.
5. **The SDK's bundled `claude` binary stays unused.** `claude-agent-sdk` ships its own copy of the CLI; the engine keeps driving the user's installed `claude` (ADR 0002 decision 2), which the guided installer now makes easy to get.
6. **Ollama can be started, only when the user asks to use it.** When Ollama is installed but nothing answers at `OLLAMA_HOST` (and that is this computer), its health says so (`can_start`) and **Start Ollama** (Settings → Engines, the assistant, the book's engine select) opens Ollama's own program (`ollama app.exe` on Windows, `open -a Ollama` on macOS, else `ollama serve`), detached, so it keeps running when the app stops. A translation, retranslation or analysis that uses such an Ollama starts it the same way, once per job, waits up to 30 seconds for it to answer and sends its request again: choosing Ollama and pressing Translate is the request. A health check or a model list never starts it, and the app never stops it. Ollama's Linux systemd service needs `sudo`, so the app shows `sudo systemctl start ollama` instead (added after 0.1.1).

## Consequences

- A user can go from a fresh install to a working engine without a terminal, except for the sign-in window, which is the vendor's.
- The app now runs third-party installers, so a compromised vendor script would run on the user's machine with the user's consent. This is the same trust the user would place in it by following the vendor's documentation by hand; the app adds no extra privilege.
- Recipes go stale when vendors change their install methods (the Homebrew `gemini-cli` formula, for example, is deprecated with removal planned for 2026-12-18). Each recipe names its source URL, `obt doctor` shows the chosen recipe, and the user guide lists the manual commands as a fallback.
- `tests/credential_guard.py` keeps failing any read of `~/.claude`, `~/.codex` or `~/.gemini`; tests cover the stricter `Origin` rule and assert that the runner never captures output from a sign-in terminal.

## Alternatives considered

- **Instructions only (status quo):** safest, but the main obstacle for non-technical users stays.
- **Use the SDK's bundled `claude` when none is installed:** saves the Claude install step, but the user would still need a terminal to sign in to a binary hidden inside our virtual environment, and ADR 0002 deliberately drives the user's own installed tool. Rejected for now.
- **Ship a private Node.js runtime for npm-based CLIs:** about 100 MB more per install and a second runtime to keep patched. Installing Node through the OS package manager is a recipe prerequisite instead.

## Revisit when

- A vendor ships an official installer API or an OS package we can depend on instead of a shell one-liner.
- The Gemini CLI's distribution changes (see the Homebrew deprecation above).
