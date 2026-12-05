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
"""

from __future__ import annotations

import logging
import os
import webbrowser
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime

import httpx2

from openbooktranslation import __version__, desktop, updates
from openbooktranslation.instance import (
    STARTUP_WAIT_SECONDS,
    InstanceInfo,
    Probe,
    find_running,
    instance_path,
    lock_path,
    probe_health,
    remove_instance,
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


@dataclass(frozen=True)
class LaunchOptions:
    open_browser: bool = True
    after_update: bool = False
    """Started by the update helper: report how the update went, and do not check again."""
    gui: bool = False
    """Started as ``obt-app`` (no console window)."""


ServeFn = Callable[..., None]


def _utcnow() -> datetime:
    return datetime.now(UTC)


def _reuse(
    info: InstanceInfo,
    options: LaunchOptions,
    announce: Callable[[str], None],
    open_url: Callable[[str], object],
) -> int:
    announce(f"OpenBookTranslation is already running at {info.url}")
    if options.open_browser:
        open_url(info.url)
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
) -> int:
    """Reuse the running app or start it; returns the exit code."""
    run_dir = settings.run_dir
    path = instance_path(run_dir)
    running = find_running(path, alive=alive, probe=probe)
    if running is not None:
        return _reuse(running, options, announce, open_url)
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
        return _reuse(running, options, announce, open_url)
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
            options=ServerOptions(auto_resume=True, latest_version=latest, after_update=outcome),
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

        try:
            run = serve_fn or serve_module.serve  # looked up now, so tests can replace it
            run(settings, config, announce=announce, open_url=open_url, on_ready=ready)
        finally:
            remove_instance(path, pid)
    finally:
        lock.release()
    return EXIT_OK
