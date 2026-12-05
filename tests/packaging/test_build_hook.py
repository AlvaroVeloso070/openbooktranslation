"""The hatchling build hook (scripts/hatch_build.py): the UI must be built before packaging."""

from __future__ import annotations

import subprocess
from pathlib import Path
from typing import Any

import pytest
from hatch_build import STATIC_DIR, CustomBuildHook, UIBuildError, ensure_ui, ui_index


def make_web_sources(root: Path) -> None:
    (root / "web").mkdir()
    (root / "web" / "package.json").write_text("{}", encoding="utf-8")


def write_index(root: Path) -> None:
    static = root / STATIC_DIR
    static.mkdir(parents=True, exist_ok=True)
    (static / "index.html").write_text("<!doctype html>", encoding="utf-8")


class FakeRun:
    """Records pnpm calls; ``build`` writes index.html unless told not to."""

    def __init__(self, root: Path, *, produce: bool = True, fail_on: str | None = None) -> None:
        self.root = root
        self.produce = produce
        self.fail_on = fail_on
        self.calls: list[list[str]] = []

    def __call__(self, args: list[str], *, check: bool) -> None:
        assert check
        self.calls.append(args)
        if self.fail_on is not None and self.fail_on in args:
            raise subprocess.CalledProcessError(3, args)
        if "build" in args and self.produce:
            write_index(self.root)


def no_pnpm(_name: str) -> str | None:
    return None


def test_a_built_ui_needs_nothing(tmp_path: Path) -> None:
    write_index(tmp_path)
    run = FakeRun(tmp_path)

    ensure_ui(tmp_path, which=no_pnpm, run=run, log=lambda _m: None)

    assert run.calls == []


def test_a_missing_ui_is_built_with_pnpm(tmp_path: Path) -> None:
    make_web_sources(tmp_path)
    run = FakeRun(tmp_path)
    logged: list[str] = []

    ensure_ui(tmp_path, which=lambda _n: "/usr/bin/pnpm", run=run, log=logged.append)

    web = str(tmp_path / "web")
    assert run.calls == [
        ["/usr/bin/pnpm", "-C", web, "install", "--frozen-lockfile"],
        ["/usr/bin/pnpm", "-C", web, "build"],
    ]
    assert ui_index(tmp_path).is_file()
    assert any("pnpm -C web build" in line for line in logged)


def test_without_pnpm_the_build_fails_with_instructions(tmp_path: Path) -> None:
    make_web_sources(tmp_path)

    with pytest.raises(UIBuildError) as exc_info:
        ensure_ui(tmp_path, which=no_pnpm, run=FakeRun(tmp_path), log=lambda _m: None)

    message = str(exc_info.value)
    assert f"{Path('server', 'static', 'index.html')} is missing" in message  # this OS's separator
    assert "pnpm is not on PATH" in message
    assert "pnpm -C web build" in message


def test_without_web_sources_the_build_fails(tmp_path: Path) -> None:
    with pytest.raises(UIBuildError, match="no web/ sources"):
        ensure_ui(tmp_path, which=lambda _n: "pnpm", run=FakeRun(tmp_path), log=lambda _m: None)


def test_a_failing_pnpm_step_fails_the_build(tmp_path: Path) -> None:
    make_web_sources(tmp_path)
    run = FakeRun(tmp_path, fail_on="install")

    with pytest.raises(UIBuildError, match=r"`pnpm install --frozen-lockfile` exited with 3"):
        ensure_ui(tmp_path, which=lambda _n: "pnpm", run=run, log=lambda _m: None)

    assert len(run.calls) == 1


def test_a_build_that_produces_nothing_fails(tmp_path: Path) -> None:
    make_web_sources(tmp_path)

    with pytest.raises(UIBuildError, match="did not produce it"):
        ensure_ui(
            tmp_path,
            which=lambda _n: "pnpm",
            run=FakeRun(tmp_path, produce=False),
            log=lambda _m: None,
        )


class _App:
    def __init__(self) -> None:
        self.messages: list[str] = []

    def display_info(self, message: str) -> None:
        self.messages.append(message)


@pytest.mark.parametrize(
    ("target", "version", "checked"),
    [
        ("wheel", "standard", True),
        ("sdist", "standard", True),
        ("wheel", "editable", False),
    ],
)
def test_the_hook_checks_every_build_but_editable_installs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, target: str, version: str, checked: bool
) -> None:
    calls: list[Path] = []
    monkeypatch.setattr("hatch_build.ensure_ui", lambda root, **_kw: calls.append(root))
    app: Any = _App()
    unused: Any = None  # the hook reads neither the build config nor the metadata
    hook = CustomBuildHook(str(tmp_path), {}, unused, unused, str(tmp_path / "dist"), target, app)

    hook.initialize(version, {})

    assert calls == ([tmp_path] if checked else [])
