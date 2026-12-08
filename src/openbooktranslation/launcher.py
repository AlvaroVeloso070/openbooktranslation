"""``obt launch``: start the app once and reuse it afterwards (E14-1), with the opt-in update
check before the start (E14-4, ADR 0011).

1. A live instance (``run/instance.json`` names a running process whose ``/api/health``
   answers): open the browser at its port and exit.
2. Otherwise take ``run/launch.lock``. If another launcher holds it, it is starting the app:
   wait for its instance file, then do as in 1.
3. With ``updates.auto: true`` and the last check 24 hours old, ask PyPI (2-second timeout).
   A newer version on an installer-based install starts the update helper and exits: the helper
   upgrades and starts the app again with ``--after-update``.
4. Serve like ``obt serve --auto-resume`` on loopback, write the instance file once the server
   answers, and remove it on exit.

With ``window: app`` (ADR 0018) the UI opens in the app's own window (a Chromium-based browser
in app mode, :mod:`~openbooktranslation.appwindow`) instead of a browser tab. The launcher that
started the server waits for that window's browser process and, once the last window is
closed, stops the server the way Quit does (running jobs stop and resume later). The UI asks
before the window closes while a translation runs. Without such a browser, the default browser
opens as before.
"""

from __future__ import annotations

import logging
import os
import time
import webbrowser
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

import httpx2

from openbooktranslation import __version__, appwindow, desktop, updates
from openbooktranslation.appwindow import WindowMode
from openbooktranslation.instance import (
    STARTUP_WAIT_SECONDS,
    InstanceInfo,
    Probe,
    find_running,
    instance_path,
    lock_path,
    probe_health,
    remove_instance,
    request_quit,
    wait_for_instance,
    write_instance,
)
from openbooktranslation.server import serve as serve_module
from openbooktranslation.server.security import is_loopback
from openbooktranslation.server.serve import ServeConfig
from openbooktranslation.server.state import ServerOptions
from openbooktranslation.settings import DEFAULT_HOST, Settings, record_update_check
from openbooktranslation.storage.errors import ProjectLockedError
from openbooktranslation.storage.lock import ProjectLock
from openbooktranslation.update_helper import pid_alive, spawn_detached

logger = logging.getLogger(__name__)

KEEP_OPEN = "Keep this window open while you use OpenBookTranslation."

EXIT_OK = 0
EXIT_NOT_STARTED = 1

HANDOFF_SECONDS = 3.0
"""A window process that ends sooner handed the URL to a browser already running with the
app's profile (a window left open by an earlier run): it was not closed by the user, so the
server keeps running."""


@dataclass(frozen=True)
class LaunchOptions:
    open_browser: bool = True
    after_update: bool = False
    """Started by the update helper: report how the update went, and do not check again."""
    gui: bool = False
    """Started as ``obt-app`` (no console window)."""
    window: WindowMode = "browser"
    """``app``: the app's own window when a Chromium-based browser is installed (the CLI passes
    the ``window`` setting); ``browser``: a tab of the default browser."""


ServeFn = Callable[..., None]


def _utcnow() -> datetime:
    return datetime.now(UTC)


OpenWindow = Callable[[str], "appwindow.AppWindow | None"]
"""Opens the UI at a URL: the app window it started, or ``None`` when a browser tab opened."""


def window_opener(
    browser: Path | None,
    profile: Path,
    open_url: Callable[[str], object],
    run: appwindow.Spawner,
) -> OpenWindow:
    """Open the app window with ``browser``, or a tab with ``open_url`` (no ``browser``, or it
    cannot be started)."""

    def open_window(url: str) -> appwindow.AppWindow | None:
        if browser is not None:
            window = appwindow.open_app_window(url, browser=browser, profile=profile, run=run)
            if window is not None:
                return window
        open_url(url)
        return None

    return open_window


WINDOW_POLL_SECONDS = 1.0
"""How often a browser that took over the app window is checked."""


def watch_window(
    window: appwindow.AppWindow,
    url: str,
    *,
    owner: Callable[[], int | None] = lambda: None,
    alive: Callable[[int], bool] = pid_alive,
    quit_app: Callable[[str], bool] = request_quit,
    fallback: Callable[[str], object] = webbrowser.open,
    monotonic: Callable[[], float] = time.monotonic,
    sleep: Callable[[float], None] = time.sleep,
    handoff_seconds: float = HANDOFF_SECONDS,
    poll_seconds: float = WINDOW_POLL_SECONDS,
) -> bool:
    """Wait until the app's windows are closed, then stop the app at ``url``; whether it was
    asked to stop.

    Usually that is when ``window``'s browser process ends. A process that ends at once either
    failed (an exit code other than 0: the UI opens in a browser tab with ``fallback``, and Quit
    stops the app) or handed the window over to a browser already running with the app's
    profile: then the app waits for that browser (``owner``, its process id) instead. When that
    one cannot be known (Windows), the app keeps running and Quit stops it."""
    started = monotonic()
    code = window.wait()
    if monotonic() - started < handoff_seconds:
        if code != 0:
            logger.warning(
                "the app window did not open (exit code %s); opening a browser tab", code
            )
            fallback(url)
            return False
        pid = owner()
        if pid is None or not alive(pid):
            logger.info("the app window opened in a browser that was already running")
            return False
        logger.info("the app window opened in the browser already running (pid %d)", pid)
        while alive(pid):
            sleep(poll_seconds)
    logger.info("the app window was closed; stopping")
    return quit_app(url)


def _reuse(
    info: InstanceInfo,
    options: LaunchOptions,
    announce: Callable[[str], None],
    open_window: OpenWindow,
) -> int:
    announce(f"OpenBookTranslation is already running at {info.url}")
    if options.open_browser:
        open_window(info.url)  # an existing server is not watched: its own launcher does that
    return EXIT_OK


def _start_update(
    settings: Settings,
    latest: str,
    announce: Callable[[str], None],
    spawn: updates.Spawner,
    find: Callable[[], desktop.Launcher],
) -> bool:
    """Start the update helper when this install can update itself."""
    method = updates.detect_install_method(settings.data_dir)
    info = updates.read_install_info(settings.data_dir)
    if info is None or not updates.can_apply(method, info):
        return False
    try:
        launcher = find()
    except desktop.LauncherNotFound as exc:
        logger.warning("not updating: %s", exc)
        return False
    announce(f"Updating OpenBookTranslation to {latest}; it opens again when the update is done.")
    updates.apply_update(
        uv_path=info.uv_path,
        data_dir=settings.data_dir,
        relaunch=launcher.command(),
        current=__version__,
        spawn=spawn,
    )
    return True


def launch(
    settings: Settings,
    options: LaunchOptions,
    *,
    announce: Callable[[str], None] = print,
    open_url: Callable[[str], object] = webbrowser.open,
    serve_fn: ServeFn | None = None,
    alive: Callable[[int], bool] = pid_alive,
    probe: Probe = probe_health,
    clock: Callable[[], datetime] = _utcnow,
    client_factory: Callable[[float], httpx2.AsyncClient] = updates.make_client,
    spawn: updates.Spawner = spawn_detached,
    find: Callable[[], desktop.Launcher] = desktop.find_launcher,
    os_name: desktop.OsName | None = None,
    startup_wait: float = STARTUP_WAIT_SECONDS,
    find_browser: Callable[[], Path | None] = appwindow.find_chromium,
    spawn_window: appwindow.Spawner = appwindow.spawn,
    watch: Callable[[appwindow.AppWindow, str], object] | None = None,
) -> int:
    """Reuse the running app or start it; returns the exit code."""
    run_dir = settings.run_dir
    path = instance_path(run_dir)
    use_window = options.open_browser and options.window == "app"
    browser = find_browser() if use_window else None
    profile = appwindow.profile_dir(settings.data_dir)
    open_window = window_opener(browser, profile, open_url, spawn_window)

    def watch_profile(window: appwindow.AppWindow, url: str) -> object:
        return watch_window(
            window,
            url,
            owner=lambda: appwindow.profile_owner_pid(profile),
            alive=alive,
            fallback=open_url,
        )

    watcher = watch or watch_profile

    running = find_running(path, alive=alive, probe=probe)
    if running is not None:
        return _reuse(running, options, announce, open_window)
    run_dir.mkdir(parents=True, exist_ok=True)
    lock = ProjectLock(lock_path(run_dir), "launcher")
    try:
        lock.acquire()
    except ProjectLockedError:
        announce("OpenBookTranslation is starting; waiting for it to answer…")
        running = wait_for_instance(path, timeout=startup_wait, alive=alive, probe=probe)
        if running is None:
            announce("Another OpenBookTranslation is starting but does not answer. Try again.")
            return EXIT_NOT_STARTED
        return _reuse(running, options, announce, open_window)
    try:
        path.unlink(missing_ok=True)  # this process holds the lock: any file is a leftover
        outcome = updates.read_outcome(run_dir) if options.after_update else None
        latest: str | None = None
        if not options.after_update:
            check = updates.check_on_launch(
                auto=settings.updates.auto,
                last_check=settings.updates.last_check,
                current=__version__,
                now=clock(),
                record=lambda when: record_update_check(settings.settings_file, when),
                client_factory=client_factory,
            )
            latest = check.latest
            if latest is not None and _start_update(settings, latest, announce, spawn, find):
                return EXIT_OK
        host = settings.host if is_loopback(settings.host) else DEFAULT_HOST
        config = ServeConfig(
            host=host,
            port=settings.port,
            open_browser=options.open_browser,
            options=ServerOptions(
                auto_resume=True,
                latest_version=latest,
                after_update=outcome,
                app_window=browser is not None,
            ),
        )
        pid = os.getpid()

        def ready(port: int) -> None:
            started = clock()
            info = InstanceInfo(
                pid=pid, port=port, version=__version__, started_at=started, host=host
            )
            write_instance(path, info)
            if (os_name or desktop.current_os()) == "windows" and not options.gui:
                announce(KEEP_OPEN)

        def open_and_watch(url: str) -> None:
            # serve() calls this on a thread of its own, so waiting for the window is fine
            window = open_window(url)
            if window is not None:
                watcher(window, url)

        try:
            run = serve_fn or serve_module.serve  # looked up now, so tests can replace it
            run(settings, config, announce=announce, open_url=open_and_watch, on_ready=ready)
        finally:
            remove_instance(path, pid)
    finally:
        lock.release()
    return EXIT_OK
