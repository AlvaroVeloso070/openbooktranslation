# ADR 0019: The UI never asks the user to run a command: add-ons and restarts go through the update helper

- **Status:** Accepted
- **Date:** 2026-12-08

## Context

In 0.3.0 the UI still told the user to open a terminal in some places:

- **Settings → Quality → Meaning checks** and the setup assistant said "Running a model inside the app needs the embed add-on: `uv tool install 'openbooktranslation[embed]'`. Then restart the app". The assistant even recommends that model.
- A PDF import with `OBT_PDF_READER=docling` and no `pdf` extra answered with `uv tool install 'openbooktranslation[pdf]'`.
- **Settings → Advanced** said to restart the server with `obt serve` after a change that needs a new server.
- The screen after **Quit** ended with "or run obt launch".

The app's readers installed it with a one-line installer and start it from an icon. A command to copy into a terminal is exactly what the installer, the self-update (ADR 0011) and the guided engine setup (ADR 0012) were built to avoid.

An extra cannot simply be added to the running app:

- It changes the app's own uv tool environment.
- `uv tool install` also writes the `obt` and `obt-app` executables again, and Windows locks them while the app runs.
- A module that failed to import stays failed in the running process.

The self-update has the same problem, and its answer works: a helper outside the environment waits for the app to exit, runs uv, and starts the app again.

## Decision

1. **The UI never shows a shell command for the user to run.** Where something needs one, it gets a button. Where this copy of the app cannot do it by itself, it gets a sentence.
2. **Add-ons install in one click, through the update helper.** `POST /api/system/addons/{name}/install` (`embed` or `pdf`) does three things:
   - It starts `update_helper.py addon`, copied out of the environment and run with the base Python, as for an update.
   - It stops the server.
   - The helper runs `uv tool install [--python X] [--with R]… openbooktranslation[<extras>]<specifier>`, writes its report and starts the app again with `--after-update`.

   The new app shows "The embed add-on is installed", or why it failed (`after_update.action == "addon"`). The tab shows "Installing the embed add-on…" in the meantime.
3. **The requirement comes from uv's own receipt** (`uv-receipt.toml` in the tool environment). The helper adds the extra to the extras already there, and keeps the version specifier, the `--with` requirements and the Python request.
   - It does not pass `--upgrade`, so uv keeps the installed version and adds only what the extra needs.
   - The receipt then lists the extra, so `uv tool upgrade` keeps it.

   We checked this by hand on 2026-12-08 with uv 0.13: an unpinned 0.2.0 install got its extra and stayed at 0.2.0, and the next `uv tool upgrade` went to 0.3.0 with the extra kept.
4. **Only an install made by the installer script can do this**, the same rule as the self-update (`uv-tool`, with its uv still there), and only when the receipt holds plain package-index requirements. A tool installed from a folder, a Git repository or a URL, with constraints or overrides, or any other kind of install (uvx, pip, a development checkout) gets this sentence: it was not installed with the installer, so it cannot add the add-on by itself; add it the same way the app was installed, or reinstall with the installer. `GET /api/system/addons` tells the UI which case applies (`can_install`, `can_restart`, and whether each add-on is installed).
5. **The install waits for running work.** It is refused (409) while a book is being translated (`job_running`), or while a model download or an engine install runs (`busy`), since the restart would stop them. The UI disables the button with the reason.
6. **In the setup assistant the install is queued.** The meaning step shows "Install the embed add-on when I finish" (on by default) instead of a button. **Finish** or **Add a book** saves the choices, waits for a model download that is still running, then installs, so the app restarts once, at the end. Closing the assistant does not install.
7. **Restart in one click.** `POST /api/system/restart` starts `update_helper.py restart`, which waits for the app to exit and starts it again (no uv, no report). **Settings → Advanced** offers **Restart now** when a change needs a new server. The quit screen only names the app menu.
8. **Messages from the server name the add-on, not a command.** `missing_extra` errors carry `addon: "pdf"`, and the UI offers the install there. The embedding error hint points to Settings → Quality.

## Consequences

- A reader who picks the in-app model gets it working without a terminal, at the cost of one restart. Running translations are never interrupted by it.
- If `uv tool install` fails (no network, say), nothing changes: the old environment starts again and the toast says why. The details are in `logs/update.log`.
- If uv ever decides to upgrade the app while it adds the extra, the outcome still says so: the report has the old and the new version.
- Some places still show commands and are follow-ups (E14): the About panel's update fallback for installs made by hand, the install and sign-in commands shown for transparency in the engine setup (ADR 0012), and the `ANTHROPIC_API_KEY` / `ant auth login` alternatives next to the API key field.
- The command line (`obt …`) keeps printing commands: it is a terminal already.

## Alternatives considered

- **`uv pip install` into the running environment**: no restart on Linux and macOS, but the receipt does not learn about the extra, so the next update could drop it, and Windows still needs the app closed for anything uv rewrites.
- **Installing the `embed` extra by default**: about 155 MB more for everyone, against ADR 0017's choice to keep the default install light. The `pdf` extra (about 1 GB) would still need a way in.
- **A terminal window with the command** (like the `terminal` mode of ADR 0012's engine recipes): those recipes need a password or other interaction. Installing an extra does not, so a window to watch would be noise.
