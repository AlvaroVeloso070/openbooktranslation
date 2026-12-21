"""The opt-in update check (E14-4, ADR 0011): PyPI's answer read through a mocked transport,
the install method, the 24-hour throttle and the update helper's command line."""

from __future__ import annotations

import json
import sys
from collections.abc import Callable, Sequence
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx2
import pytest

from openbooktranslation import updates
from openbooktranslation.updates import InstallInfo

NOW = datetime(2026, 12, 5, 12, 0, tzinfo=UTC)


def pypi(*versions: str, yanked: Sequence[str] = (), info: str | None = None) -> dict[str, Any]:
    releases = {
        version: [{"filename": f"x-{version}.whl", "yanked": version in yanked}]
        for version in versions
    }
    return {"info": {"version": info or (versions[-1] if versions else "0")}, "releases": releases}


class Recorder:
    """A mock transport that records every request."""

    def __init__(self, handler: Callable[[httpx2.Request], httpx2.Response]) -> None:
        self.requests: list[httpx2.Request] = []
        self.handler = handler

    def __call__(self, request: httpx2.Request) -> httpx2.Response:
        self.requests.append(request)
        return self.handler(request)

    def client(self, timeout: float = 3.0) -> httpx2.AsyncClient:
        return updates.make_client(timeout, transport=httpx2.MockTransport(self))


def answering(data: object, status: int = 200) -> Recorder:
    return Recorder(lambda _request: httpx2.Response(status, json=data))


async def latest(recorder: Recorder, current: str) -> str | None:
    async with recorder.client() as client:
        return await updates.check_latest(client, current)


# ---------------------------------------------------------------- check_latest


@pytest.mark.parametrize(
    ("current", "expected"),
    [
        ("0.1.0", "0.2.0"),  # newer
        ("0.2.0", None),  # equal
        ("0.3.0", None),  # older on PyPI
    ],
)
async def test_newer_equal_older(current: str, expected: str | None) -> None:
    assert await latest(answering(pypi("0.1.0", "0.2.0")), current) == expected


async def test_pre_releases_only_for_pre_release_installs() -> None:
    data = pypi("0.1.0", "0.2.0rc1", info="0.1.0")

    assert await latest(answering(data), "0.1.0") is None
    assert await latest(answering(data), "0.1.0rc2") == "0.2.0rc1"
    assert await latest(answering(pypi("0.1.0", "0.2.0", "0.3.0a1")), "0.2.0rc1") == "0.3.0a1"


async def test_yanked_and_invalid_versions_are_skipped() -> None:
    data = pypi("0.1.0", "0.2.0", yanked=["0.2.0"], info="0.1.0")
    data["releases"]["not a version"] = [{"yanked": False}]
    data["releases"]["0.5.0"] = []  # no files

    assert await latest(answering(data), "0.1.0") is None


async def test_info_version_alone_is_enough() -> None:
    assert await latest(answering({"info": {"version": "1.0.0"}}), "0.9.0") == "1.0.0"


@pytest.mark.parametrize(
    "recorder",
    [
        Recorder(lambda _r: httpx2.Response(200, content=b"<html>not json")),
        Recorder(lambda _r: httpx2.Response(200, json=["a", "list"])),
        Recorder(lambda _r: httpx2.Response(503, text="down")),
        Recorder(lambda _r: httpx2.Response(200, json={"releases": "nope", "info": 3})),
    ],
    ids=["not-json", "a-list", "http-503", "odd-shapes"],
)
async def test_malformed_answers_give_none(recorder: Recorder) -> None:
    assert await latest(recorder, "0.1.0") is None


async def test_a_timeout_gives_none() -> None:
    def timeout(request: httpx2.Request) -> httpx2.Response:
        raise httpx2.ReadTimeout("slow", request=request)

    assert await latest(Recorder(timeout), "0.1.0") is None


async def test_an_installed_version_that_cannot_be_compared() -> None:
    with pytest.raises(updates.UpdateCheckError, match="cannot be compared"):
        async with answering(pypi("1.0")).client() as client:
            await updates.fetch_latest(client, "not-a-version")


async def test_the_request_says_nothing_about_the_user() -> None:
    recorder = answering(pypi("0.1.0"))

    await latest(recorder, "0.1.0")

    (request,) = recorder.requests
    assert request.method == "GET"
    assert str(request.url) == "https://pypi.org/pypi/openbooktranslation/json"
    assert request.url.query == b""
    assert request.headers["User-Agent"] == "openbooktranslation-update-check"
    assert "cookie" not in request.headers
    assert "0.1.0" not in str(request.headers)  # not even the installed version


# ---------------------------------------------------------------- the throttle


def test_check_due() -> None:
    assert updates.check_due(None, NOW)
    assert not updates.check_due(NOW - timedelta(hours=23, minutes=59), NOW)
    assert updates.check_due(NOW - timedelta(hours=24), NOW)
    assert updates.check_due(NOW + timedelta(hours=1), NOW)  # the clock went back
    naive = (NOW - timedelta(hours=1)).replace(tzinfo=None)
    assert not updates.check_due(naive, NOW)


def launch_check(
    recorder: Recorder, *, auto: bool | None, last_check: datetime | None, timeout: float = 2.0
) -> tuple[updates.LaunchCheck, list[datetime]]:
    recorded: list[datetime] = []
    result = updates.check_on_launch(
        auto=auto,
        last_check=last_check,
        current="0.1.0",
        now=NOW,
        record=recorded.append,
        client_factory=recorder.client,
        timeout=timeout,
    )
    return result, recorded


@pytest.mark.parametrize("auto", [None, False])
def test_the_launcher_never_checks_without_consent(auto: bool | None) -> None:
    recorder = answering(pypi("9.0"))

    result, recorded = launch_check(recorder, auto=auto, last_check=None)

    assert result == updates.LaunchCheck()
    assert recorder.requests == []
    assert recorded == []


def test_the_launcher_checks_once_a_day() -> None:
    recorder = answering(pypi("0.1.0", "0.2.0"))

    skipped, _ = launch_check(recorder, auto=True, last_check=NOW - timedelta(hours=2))
    assert skipped == updates.LaunchCheck()
    assert recorder.requests == []

    found, recorded = launch_check(recorder, auto=True, last_check=NOW - timedelta(days=2))
    assert found == updates.LaunchCheck(checked=True, latest="0.2.0")
    assert recorded == [NOW]
    assert len(recorder.requests) == 1


def test_the_launcher_check_gives_up_after_its_timeout() -> None:
    def slow(request: httpx2.Request) -> httpx2.Response:
        raise httpx2.ConnectTimeout("no answer", request=request)

    timeouts: list[float] = []
    recorder = Recorder(slow)

    def factory(timeout: float) -> httpx2.AsyncClient:
        timeouts.append(timeout)
        return recorder.client(timeout)

    result = updates.check_on_launch(
        auto=True,
        last_check=None,
        current="0.1.0",
        now=NOW,
        record=lambda _when: None,
        client_factory=factory,
    )

    assert result == updates.LaunchCheck(checked=True, latest=None)
    assert timeouts == [updates.LAUNCH_TIMEOUT_SECONDS] == [2.0]


async def _never(_request: httpx2.Request) -> httpx2.Response:
    import asyncio

    await asyncio.sleep(30)
    raise AssertionError("unreachable")  # pragma: no cover


def test_the_launcher_check_has_an_overall_deadline() -> None:
    class Hanging(httpx2.AsyncBaseTransport):
        async def handle_async_request(self, request: httpx2.Request) -> httpx2.Response:
            return await _never(request)

    def factory(timeout: float) -> httpx2.AsyncClient:
        return updates.make_client(timeout, transport=Hanging())

    started = datetime.now(UTC)
    result = updates.check_on_launch(
        auto=True,
        last_check=None,
        current="0.1.0",
        now=NOW,
        record=lambda _when: None,
        client_factory=factory,
        timeout=0.05,
    )

    assert result == updates.LaunchCheck(checked=True, latest=None)
    assert datetime.now(UTC) - started < timedelta(seconds=5)


def test_errors_around_the_launcher_check_are_silent() -> None:
    def broken_record(_when: datetime) -> None:
        raise OSError("read-only disk")

    def broken_factory(_timeout: float) -> httpx2.AsyncClient:
        raise RuntimeError("no client")

    result = updates.check_on_launch(
        auto=True,
        last_check=None,
        current="0.1.0",
        now=NOW,
        record=broken_record,
        client_factory=broken_factory,
    )

    assert result == updates.LaunchCheck(checked=True, latest=None)


# ---------------------------------------------------------------- install method


def write_install(data_dir: Path, **extra: Any) -> None:
    info = {"method": "uv-tool", "uv_path": "/bin/uv", "installed_at": NOW.isoformat(), **extra}
    (data_dir / "install.json").write_text(json.dumps(info), encoding="utf-8")


def tool_env(root: Path) -> Path:
    env = root / "uv" / "tools" / "openbooktranslation"
    env.mkdir(parents=True)
    (env / "uv-receipt.toml").write_text("[tool]\n", encoding="utf-8")
    return env


def no_direct_url() -> dict[str, Any] | None:
    return None


def test_uv_tool_needs_install_json_and_a_tool_environment(data_dir: Path, tmp_path: Path) -> None:
    env = tool_env(tmp_path)
    detect = updates.detect_install_method

    assert detect(data_dir, prefix=env, direct_url=no_direct_url) == "other"
    write_install(data_dir)
    assert detect(data_dir, prefix=env, direct_url=no_direct_url) == "uv-tool"
    assert detect(data_dir, prefix=tmp_path / "venv", direct_url=no_direct_url) == "other"

    write_install(data_dir, tool_dir=str(tmp_path / "uv" / "tools"))
    assert detect(data_dir, prefix=env, direct_url=no_direct_url) == "uv-tool"
    write_install(data_dir, tool_dir=str(tmp_path / "elsewhere"))
    assert detect(data_dir, prefix=env, direct_url=no_direct_url) == "other"


def test_uvx_editable_and_other(data_dir: Path, tmp_path: Path) -> None:
    cache_env = tmp_path / ".cache" / "uv" / "archive-v0" / "Ab12"
    detect = updates.detect_install_method

    assert detect(data_dir, prefix=cache_env, direct_url=no_direct_url) == "uvx"
    editable = {"url": "file:///src", "dir_info": {"editable": True}}
    assert detect(data_dir, prefix=cache_env, direct_url=lambda: editable) == "editable"
    from_path = {"url": "file:///x.whl", "archive_info": {}}
    assert detect(data_dir, prefix=tmp_path / "venv", direct_url=lambda: from_path) == "other"
    assert detect(data_dir, prefix=tmp_path, direct_url=lambda: {"dir_info": "odd"}) == "other"


def test_an_unreadable_install_json_counts_as_none(data_dir: Path) -> None:
    (data_dir / "install.json").write_text("{not json", encoding="utf-8")
    assert updates.read_install_info(data_dir) is None
    (data_dir / "install.json").write_text('{"method": "pip"}', encoding="utf-8")
    assert updates.read_install_info(data_dir) is None


def test_the_test_environment_is_detected_without_arguments(data_dir: Path) -> None:
    # The checkout is installed in editable mode by `uv sync`.
    assert updates.detect_install_method(data_dir) in ("editable", "other")


def test_install_info_round_trip(data_dir: Path) -> None:
    info = InstallInfo(method="uv-tool", uv_path="/bin/uv", installed_at=NOW, tool_dir="/t")

    path = updates.write_install_info(data_dir / "new", info)

    assert path.name == "install.json"
    assert updates.read_install_info(data_dir / "new") == info


def test_update_commands(tmp_path: Path) -> None:
    plain = tmp_path / "venv"
    plain.mkdir()
    assert updates.update_command("uv-tool", prefix=plain) == "uv tool upgrade openbooktranslation"
    assert updates.update_command("uvx", prefix=plain) == "uvx openbooktranslation@latest serve"
    assert updates.update_command("editable", prefix=plain) == "git pull && uv sync"
    assert (
        updates.update_command("other", prefix=plain) == "pip install --upgrade openbooktranslation"
    )
    # A uv tool installed by hand (no install.json): uv's own command.
    assert updates.update_command("other", prefix=tool_env(tmp_path)).startswith("uv tool upgrade")
    assert updates.update_command("other")  # this environment


def test_can_apply(tmp_path: Path) -> None:
    uv = tmp_path / "uv"
    uv.write_text("", encoding="utf-8")
    info = InstallInfo(method="uv-tool", uv_path=str(uv), installed_at=NOW)

    assert updates.can_apply("uv-tool", info)
    assert not updates.can_apply("uv-tool", None)
    assert not updates.can_apply("other", info)
    assert not updates.can_apply("uv-tool", info.model_copy(update={"uv_path": str(tmp_path)}))


# ---------------------------------------------------------------- applying


def test_apply_update_starts_the_helper_outside_the_environment(
    data_dir: Path, tmp_path: Path
) -> None:
    spawned: list[list[str]] = []

    command = updates.apply_update(
        uv_path="/home/a b/.local/bin/uv",
        data_dir=data_dir,
        relaunch=["/home/a b/bin/obt", "launch"],
        current="0.1.0",
        wait_pid=4242,
        spawn=lambda cmd: spawned.append(list(cmd)),
        temp_root=tmp_path,
    )

    assert spawned == [command]
    python, isolated, helper, action = command[:4]
    assert python == updates.base_interpreter()
    assert isolated == "-I"
    assert action == "upgrade"
    helper_path = Path(helper)
    assert helper_path.parent.parent == tmp_path  # copied out of the package
    assert helper_path.read_text(encoding="utf-8") == Path(
        updates.update_helper.__file__
    ).read_text(encoding="utf-8")
    rest = command[4:]
    assert rest[rest.index("--uv") + 1] == "/home/a b/.local/bin/uv"
    assert rest[rest.index("--wait-pid") + 1] == "4242"
    assert rest[rest.index("--log") + 1] == str(data_dir / "logs" / "update.log")
    assert rest[rest.index("--result") + 1] == str(data_dir / "run" / "update-result.json")
    assert rest[rest.index("--old-version") + 1] == "0.1.0"
    assert rest[rest.index("--") + 1 :] == ["/home/a b/bin/obt", "launch"]


def test_start_uninstall(tmp_path: Path) -> None:
    spawned: list[list[str]] = []

    command = updates.start_uninstall(
        uv_path="/bin/uv",
        wait_pids=[1, 2],
        log=None,
        spawn=lambda cmd: spawned.append(list(cmd)),
        temp_root=tmp_path,
    )

    assert spawned == [command]
    assert command[3] == "uninstall"
    assert command.count("--wait-pid") == 2
    assert "--log" not in command
    assert "--" not in command


def test_base_interpreter_is_outside_a_virtual_environment() -> None:
    base = getattr(sys, "_base_executable", None) or sys.executable
    assert updates.base_interpreter(platform="linux") == str(base)
    assert updates.base_interpreter(platform="darwin") == str(base)


def test_base_interpreter_on_windows_prefers_the_windowless_python(tmp_path: Path) -> None:
    python = tmp_path / "python.exe"
    python.write_bytes(b"")

    assert updates.base_interpreter(platform="win32", base=str(python)) == str(python)
    (tmp_path / "pythonw.exe").write_bytes(b"")
    assert updates.base_interpreter(platform="win32", base=str(python)) == str(
        tmp_path / "pythonw.exe"
    )


def test_base_interpreter_defaults_to_this_os() -> None:
    assert updates.base_interpreter() == updates.base_interpreter(platform=sys.platform)


# ---------------------------------------------------------------- the helper's report


def test_read_outcome_consumes_the_report(tmp_path: Path) -> None:
    path = updates.result_path(tmp_path)
    path.write_text(
        json.dumps({"ok": True, "from": "0.1.0", "to": "0.2.0", "at": NOW.isoformat()}),
        encoding="utf-8",
    )

    outcome = updates.read_outcome(tmp_path)

    assert outcome == updates.UpdateOutcome(
        ok=True, old_version="0.1.0", new_version="0.2.0", error=None, at=NOW
    )
    assert not path.exists()
    assert updates.read_outcome(tmp_path) is None


@pytest.mark.parametrize(
    ("content", "expected"),
    [
        ("[1, 2]", None),
        ("{broken", None),
        (
            '{"ok": false, "from": "0.1.0", "error": "no network", "at": "yesterday"}',
            updates.UpdateOutcome(False, "0.1.0", None, "no network", None),
        ),
    ],
)
def test_read_outcome_odd_reports(
    tmp_path: Path, content: str, expected: updates.UpdateOutcome | None
) -> None:
    updates.result_path(tmp_path).write_text(content, encoding="utf-8")

    assert updates.read_outcome(tmp_path) == expected


def test_read_outcome_of_an_addon_install(tmp_path: Path) -> None:
    updates.result_path(tmp_path).write_text(
        json.dumps(
            {"ok": True, "from": "0.3.0", "to": "0.3.0", "action": "addon", "addon": "embed"}
        ),
        encoding="utf-8",
    )

    outcome = updates.read_outcome(tmp_path)

    assert outcome is not None
    assert (outcome.action, outcome.addon, outcome.ok) == ("addon", "embed", True)


def test_an_old_report_or_an_odd_action_counts_as_an_update(tmp_path: Path) -> None:
    updates.result_path(tmp_path).write_text('{"ok": true, "action": "dance"}', encoding="utf-8")

    outcome = updates.read_outcome(tmp_path)

    assert outcome is not None
    assert (outcome.action, outcome.addon) == ("update", None)
