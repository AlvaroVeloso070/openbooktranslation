# ADR 0018: The app opens in its own window (a Chromium-based browser in app mode)

- **Status:** Accepted
- **Date:** 2026-12-08

## Context

`obt launch` (E14) started the local server and opened the UI in a tab of the default browser. Readers who start the app from its menu icon expect an app: a window of its own, without tabs or an address bar, that they can find in the dock and close like any other app. A browser tab among a dozen others does not feel like that, and closing it left the server running in the background until **Quit**.

ADR 0009 and E14 had kept a native desktop shell (Tauri, Electron) as a follow-up. Such a shell is a second packaging and release pipeline: Rust or Node builds for every system in CI, an Apple Developer ID and a Windows code-signing certificate, a native updater that would replace ADR 0011's, and a bundled Python sidecar of more than 500 MB (the `claude-agent-sdk` wheel alone carries a ~400 MB binary).

## Decision

1. **`obt launch` opens the UI in a Chromium-based browser in app mode** when Chrome, Chromium, Edge or Brave is installed (`appwindow.py`). The command line is `--app=<url> --user-data-dir=<data>/app-window --class=openbooktranslation --no-first-run --no-default-browser-check --window-size=1280,860`. Edge is always present on Windows. Browsers packaged as a snap or a Flatpak are skipped, because their sandbox cannot use a profile folder in the data directory. Without a suitable browser the default browser opens a tab, as before. `obt serve` always uses the default browser.
2. **The window has a browser profile of its own** (`<data>/app-window`), apart from the user's everyday profile. Its cookies and history stay out of the user's browser. The browser process started by the launcher then lives exactly as long as the app's windows.
3. **Closing the last window stops the app.** The launcher that started the server waits for that browser process, then sends `POST /api/system/quit`, the same graceful stop as **Quit**: running jobs stop and resume later.
   - A process that ends within 3 seconds with exit code 0 handed the window over to a browser already running with the profile, for example a window left open by the run before an update. On Linux and macOS the launcher then reads the profile's `SingletonLock` link (`<host>-<pid>`) and waits for that browser instead. On Windows it cannot know, so the app keeps running until **Quit**.
   - A process that ends at once with an error (no display, a broken profile) opens a browser tab instead.
   - A second click on the icon opens another window in the running browser and starts no watch.
4. **While a translation runs, the UI asks before the window closes.** `GET /api/health` reports `app_window: true`, and the UI then handles `beforeunload` with the browser's own "Leave site?" prompt. Browsers do not allow custom text there, and they only show the prompt on a page the user has interacted with. A reload asks too. After **Quit**, the UI calls `window.close()`. If the browser refuses (it may after the page navigated), the "stopped" screen stays and says the window can be closed.
5. **A setting chooses the mode**: `window: app | browser` in `settings.yaml` (default `app`), editable in **Settings → Advanced**. `obt launch --browser` forces a tab once.
6. **The Linux desktop entry names the window class** (`StartupWMClass=openbooktranslation`), so docks group the window under the app's icon.

## Consequences

- The app looks and behaves like an installed app on the three systems, with no change to packaging, the installer or the self-update (ADR 0011). The UI runs in the same engine the end-to-end tests use (Chromium).
- On macOS the window shows the browser's icon in the Dock (a second instance of it), not the app's. On Windows the taskbar groups it with the browser.
- The window profile is a full browser profile in the data folder, typically 20–50 MB once used. `obt uninstall --purge` removes it with the rest of the data.
- Users without a Chromium-based browser, or with one only as a snap or a Flatpak (Ubuntu's default Chromium), keep the browser tab.
- A native shell (Tauri) is still possible later and would replace this. It stays a follow-up in E14.

## Alternatives considered

- **pywebview** (the system's web view from Python): a real native window without a bundled browser, but the UI would run on three engines (WebKitGTK, WKWebView, WebView2). The reader, downloads and PDF tabs would need testing on each of them, and on Linux it needs system packages that a one-line installer cannot add.
- **Tauri with a Python sidecar**: native installers and a native updater, at the cost described in *Context*.
- **Electron**: the cost of Tauri plus a ~150 MB bundled Chromium, which app mode gets from the browser already installed.
- **An installable web app (PWA manifest only)**: the server picks a free port at every start, so the app's origin changes and an installed PWA breaks. A PWA also cannot start the server.
