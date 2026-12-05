"""Credential guard over the engine setup code (ADR 0002, ADR 0012): installing, planning and
signing in never open ``~/.claude``, ``~/.codex`` or ``~/.gemini``."""

from __future__ import annotations

import asyncio
import re
import sys
from pathlib import Path
from typing import Any

import pytest

import openbooktranslation.engines.install as install_package
from openbooktranslation.engines import locate
from openbooktranslation.engines.install.plan import plan_install, tool_which
from openbooktranslation.engines.install.recipes import InstallRecipe
from openbooktranslation.engines.install.runner import InstallRunner
from openbooktranslation.engines.install.signin import SIGN_IN, sign_in_argv
from openbooktranslation.engines.install.terminal import open_terminal
from openbooktranslation.server import fake_setup, model_pull
from openbooktranslation.server.routers import engine_setup

SETUP_MODULES = [
    *sorted(Path(install_package.__file__).parent.glob("*.py")),
    Path(engine_setup.__file__),
    Path(fake_setup.__file__),
    Path(model_pull.__file__),
]
CREDENTIAL_PATH = re.compile(r"""[~/\\"'](\.claude|\.codex|\.gemini)\b""")
READS = re.compile(r"\b(open|read_text|read_bytes|iterdir|glob|listdir|scandir)\(")


@pytest.mark.parametrize("path", SETUP_MODULES, ids=lambda p: p.name)
def test_setup_code_names_no_credential_folder_and_reads_no_files(path: Path) -> None:
    source = path.read_text(encoding="utf-8")

    assert not CREDENTIAL_PATH.search(source), path
    assert not READS.search(source), path


async def test_planning_installing_and_signing_in_open_no_credential_file(
    credential_guard: list[str], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # A home with the vendors' folders in it: nothing may look inside them.
    home = tmp_path / "home"
    for name in (".claude", ".codex", ".gemini"):
        (home / name).mkdir(parents=True)
        (home / name / "credentials.json").write_text("{}", encoding="utf-8")
    monkeypatch.setattr(locate, "default_home", lambda: home)

    which = tool_which(lambda _name: None)
    for engine_id in ("claude-subscription", "codex-cli", "gemini-cli", "ollama"):
        for platform in ("linux", "darwin", "win32"):
            plan_install(engine_id, platform, which)

    spawned: list[dict[str, Any]] = []
    for engine_id in SIGN_IN:
        argv = sign_in_argv(engine_id, f"/bin/{engine_id}")
        assert argv is not None
        open_terminal(
            argv,
            platform="linux",
            which=lambda name: f"/usr/bin/{name}" if name == "xterm" else None,
            env={"DISPLAY": ":0"},
            spawn=lambda _args, **kwargs: spawned.append(kwargs),
        )

    recipe = InstallRecipe(
        id="fake.codex-cli",
        engine_id="codex-cli",
        tool="codex",
        vendor="Test",
        os="linux",
        method="script",
        argv=(sys.executable, "-c", "print('ok')"),
        documented_command="print('ok')",
        source_url="https://example.com",
    )
    runner = InstallRunner(cwd=tmp_path)
    run = runner.start("codex-cli", recipe, list(recipe.argv))
    await asyncio.wait_for(runner.wait(run), 30)

    assert run.status == "succeeded"
    assert len(spawned) == len(SIGN_IN)
    assert credential_guard == []
