"""``engines/locate.py``: tool lookup beyond PATH (ADR 0012), on a fake file system per OS."""

from __future__ import annotations

import os
import pathlib
import stat
import sys
from collections.abc import Iterator, Mapping
from pathlib import Path

import pytest

from openbooktranslation.engines import locate
from openbooktranslation.engines.locate import (
    LocatedTool,
    Which,
    child_env,
    find_cli,
    path_key,
    standard_dirs,
)
from openbooktranslation.engines.locate import default_home as real_default_home
from openbooktranslation.engines.locate import default_root as real_default_root
from tests.credential_guard import install_credential_guard

ON_WINDOWS = sys.platform == "win32"
NO_EXECUTE_BIT = pytest.mark.skipif(
    ON_WINDOWS,
    reason="Windows file systems have no execute bit to clear (os.access(X_OK) is true for any "
    "file), so a non-executable file cannot exist here",
)


def _nothing(_name: str) -> str | None:
    return None


def make_tool(path: Path, *, executable: bool = True) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    mode = path.stat().st_mode
    path.chmod(mode | stat.S_IXUSR if executable else mode & ~0o111)
    return path


class Fs:
    """A fake machine: a home folder, a root for system folders and an environment."""

    def __init__(self, tmp_path: Path, platform: str, env: Mapping[str, str] | None = None):
        self.home = tmp_path / "home"
        self.root = tmp_path / "root"
        self.home.mkdir(parents=True, exist_ok=True)
        self.root.mkdir(parents=True, exist_ok=True)
        self.platform = platform
        self.env = dict(env or {})

    def sys(self, absolute: str) -> Path:
        return self.root / absolute.lstrip("/")

    def find(
        self, name: str, override: str | None = None, which: Which = _nothing
    ) -> LocatedTool | None:
        return find_cli(
            name,
            override,
            which=which,
            platform=self.platform,
            home=self.home,
            env=self.env,
            root=self.root,
        )


# ---------------------------------------------------------------- order


def test_override_wins_over_path_and_standard_locations(tmp_path: Path) -> None:
    fs = Fs(tmp_path, "linux")
    make_tool(fs.home / ".local" / "bin" / "claude")
    custom = make_tool(tmp_path / "custom" / "claude")

    found = fs.find("claude", str(custom), which=lambda _: "/usr/bin/claude")

    assert found == LocatedTool(str(custom), "settings")
    assert found is not None
    assert found.source_label == "settings"


def test_override_may_name_the_folder(tmp_path: Path) -> None:
    fs = Fs(tmp_path, "linux")
    custom = make_tool(tmp_path / "custom" / "codex")

    assert fs.find("codex", str(custom.parent)) == LocatedTool(str(custom), "settings")


def test_a_wrong_override_falls_back_to_path(tmp_path: Path) -> None:
    fs = Fs(tmp_path, "linux")
    empty = tmp_path / "empty"
    empty.mkdir()

    assert fs.find("claude", str(tmp_path / "missing"), which=lambda _: "/x/claude") == (
        LocatedTool("/x/claude", "path")
    )
    assert fs.find("claude", str(empty), which=lambda _: "/x/claude") == (
        LocatedTool("/x/claude", "path")
    )


def test_path_comes_before_standard_locations(tmp_path: Path) -> None:
    fs = Fs(tmp_path, "linux")
    make_tool(fs.home / ".local" / "bin" / "gemini")

    found = fs.find("gemini", which=lambda name: f"/on/path/{name}")

    assert found == LocatedTool("/on/path/gemini", "path")
    assert found is not None
    assert found.source_label == "PATH"


def test_which_defaults_to_shutil_which_at_call_time(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(locate.shutil, "which", lambda name: f"/patched/{name}")

    assert find_cli("claude", home=tmp_path, root=tmp_path, env={}) == LocatedTool(
        "/patched/claude", "path"
    )


def test_nothing_found(tmp_path: Path) -> None:
    assert Fs(tmp_path, "linux").find("claude") is None
    assert Fs(tmp_path, "darwin").find("claude") is None
    assert Fs(tmp_path, "win32").find("claude") is None


def test_defaults_come_from_this_machine(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    # tests/conftest.py points default_home/default_root at an empty tree
    monkeypatch.setattr(locate, "default_home", lambda: tmp_path)
    # the Claude installer's file on this OS (Windows runs it by its extension)
    tool = make_tool(tmp_path / ".local" / "bin" / ("claude.exe" if ON_WINDOWS else "claude"))

    found = find_cli("claude", which=_nothing)

    assert found == LocatedTool(str(tool), "standard")
    assert locate.default_home() == tmp_path


def test_real_defaults() -> None:
    # captured at import, before tests/conftest.py points them at an empty tree
    assert real_default_home() == Path.home()
    assert real_default_root() == Path("/")


# ---------------------------------------------------------------- standard locations per OS

LINUX_LOCATIONS = [
    ("home", ".local/bin"),
    ("home", ".claude/local"),
    ("home", ".npm-global/bin"),
    ("home", ".volta/bin"),
    ("root", "home/linuxbrew/.linuxbrew/bin"),
    ("root", "usr/local/bin"),
    ("root", "snap/bin"),
    ("root", "usr/bin"),
]
MACOS_LOCATIONS = [
    ("home", ".local/bin"),
    ("home", ".claude/local"),
    ("home", ".npm-global/bin"),
    ("home", ".volta/bin"),
    ("root", "opt/homebrew/bin"),
    ("root", "usr/local/bin"),
    ("root", "usr/bin"),
    ("root", "Applications/Ollama.app/Contents/Resources"),
]


@pytest.mark.parametrize(("base", "folder"), LINUX_LOCATIONS)
def test_each_linux_standard_location(tmp_path: Path, base: str, folder: str) -> None:
    fs = Fs(tmp_path, "linux")
    tool = make_tool(getattr(fs, base) / folder / "claude")

    assert fs.find("claude") == LocatedTool(str(tool), "standard")


@pytest.mark.parametrize(("base", "folder"), MACOS_LOCATIONS)
def test_each_macos_standard_location(tmp_path: Path, base: str, folder: str) -> None:
    fs = Fs(tmp_path, "darwin")
    tool = make_tool(getattr(fs, base) / folder / "ollama")

    assert fs.find("ollama") == LocatedTool(str(tool), "standard")


def test_macos_has_no_snap_and_linux_no_homebrew_prefix(tmp_path: Path) -> None:
    mac = Fs(tmp_path / "mac", "darwin")
    linux = Fs(tmp_path / "linux", "linux")

    mac_dirs = standard_dirs(platform="darwin", home=mac.home, env={}, root=mac.root)
    linux_dirs = standard_dirs(platform="linux", home=linux.home, env={}, root=linux.root)

    assert mac.sys("/snap/bin") not in mac_dirs
    assert linux.sys("/opt/homebrew/bin") not in linux_dirs


def test_standard_locations_are_searched_in_order(tmp_path: Path) -> None:
    fs = Fs(tmp_path, "linux")
    first = make_tool(fs.home / ".local" / "bin" / "claude")
    make_tool(fs.sys("/usr/local/bin") / "claude")

    assert fs.find("claude") == LocatedTool(str(first), "standard")


@pytest.mark.parametrize("variable", ["npm_config_prefix", "NPM_CONFIG_PREFIX"])
def test_npm_prefix_from_the_environment(tmp_path: Path, variable: str) -> None:
    prefix = tmp_path / "npm-prefix"
    fs = Fs(tmp_path, "linux", {variable: str(prefix)})
    tool = make_tool(prefix / "bin" / "gemini")

    assert fs.find("gemini") == LocatedTool(str(tool), "standard")


def test_latest_nvm_node_version(tmp_path: Path) -> None:
    fs = Fs(tmp_path, "linux")
    versions = fs.home / ".nvm" / "versions" / "node"
    make_tool(versions / "v18.20.1" / "bin" / "gemini")
    newest = make_tool(versions / "v22.3.0" / "bin" / "gemini")
    make_tool(versions / "v20.11.0" / "bin" / "gemini")
    (versions / "not-a-version").mkdir()
    (versions / "v99.0.0").write_text("a file, not a folder", encoding="utf-8")

    assert fs.find("gemini") == LocatedTool(str(newest), "standard")


def test_nvm_dir_from_the_environment(tmp_path: Path) -> None:
    nvm = tmp_path / "nvm"
    fs = Fs(tmp_path, "darwin", {"NVM_DIR": str(nvm)})
    tool = make_tool(nvm / "versions" / "node" / "v20.0.0" / "bin" / "node")

    assert fs.find("node") == LocatedTool(str(tool), "standard")


def test_nvm_without_any_node(tmp_path: Path) -> None:
    fs = Fs(tmp_path, "linux")
    (fs.home / ".nvm").mkdir()

    assert fs.find("node") is None


@NO_EXECUTE_BIT
def test_a_non_executable_file_is_skipped(tmp_path: Path) -> None:
    fs = Fs(tmp_path, "linux")
    make_tool(fs.home / ".local" / "bin" / "claude", executable=False)
    usable = make_tool(fs.sys("/usr/local/bin") / "claude")
    (fs.home / ".npm-global" / "bin" / "claude").mkdir(parents=True)  # a folder, not a file

    assert fs.find("claude") == LocatedTool(str(usable), "standard")


@NO_EXECUTE_BIT
def test_a_non_executable_override_is_skipped(tmp_path: Path) -> None:
    fs = Fs(tmp_path, "linux")
    custom = make_tool(tmp_path / "custom" / "claude", executable=False)

    assert fs.find("claude", str(custom)) is None


def test_an_unreadable_location_is_skipped(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    fs = Fs(tmp_path, "linux")
    usable = make_tool(fs.sys("/usr/bin") / "claude")
    real_is_file = pathlib.Path.is_file

    def is_file(self: Path) -> bool:
        if ".local" in self.parts:
            raise PermissionError(13, "Permission denied")
        return real_is_file(self)

    monkeypatch.setattr(pathlib.Path, "is_file", is_file)

    assert fs.find("claude") == LocatedTool(str(usable), "standard")


# ---------------------------------------------------------------- Windows


def windows(tmp_path: Path, **extra: str) -> tuple[Fs, dict[str, Path]]:
    folders = {name: tmp_path / name.lower() for name in ("APPDATA", "LOCALAPPDATA", "USERPROFILE")}
    env = {name: str(path) for name, path in folders.items()} | extra
    return Fs(tmp_path, "win32", env), folders


def test_windows_npm_folder_with_cmd_shim(tmp_path: Path) -> None:
    fs, folders = windows(tmp_path)
    npm = folders["APPDATA"] / "npm"
    make_tool(npm / "gemini")  # npm's sh script for Git Bash: not for Windows
    make_tool(npm / "gemini.ps1")
    shim = make_tool(npm / "gemini.cmd")

    assert fs.find("gemini") == LocatedTool(str(shim), "standard")


def test_windows_pathext_order(tmp_path: Path) -> None:
    fs, folders = windows(tmp_path, PATHEXT=".EXE;.CMD")
    local_bin = folders["USERPROFILE"] / ".local" / "bin"
    make_tool(local_bin / "claude.cmd")
    exe = make_tool(local_bin / "claude.exe")

    assert fs.find("claude") == LocatedTool(str(exe), "standard")


def test_windows_name_with_an_extension(tmp_path: Path) -> None:
    fs, folders = windows(tmp_path)
    exe = make_tool(folders["USERPROFILE"] / ".local" / "bin" / "claude.exe")

    assert fs.find("claude.exe") == LocatedTool(str(exe), "standard")


@pytest.mark.parametrize(
    ("variable", "folder", "name"),
    [
        ("LOCALAPPDATA", "Programs/Ollama", "ollama.exe"),
        ("LOCALAPPDATA", "Microsoft/WinGet/Links", "claude.exe"),
        ("USERPROFILE", ".local/bin", "claude.exe"),
        ("APPDATA", "npm", "codex.cmd"),
    ],
)
def test_each_windows_standard_location(
    tmp_path: Path, variable: str, folder: str, name: str
) -> None:
    fs, folders = windows(tmp_path)
    tool = make_tool(folders[variable] / folder / name)

    assert fs.find(Path(name).stem) == LocatedTool(str(tool), "standard")


def test_windows_node_folders(tmp_path: Path) -> None:
    program_files = tmp_path / "Program Files"
    nvm = tmp_path / "nvm-link"
    fs, _ = windows(tmp_path, ProgramFiles=str(program_files), NVM_SYMLINK=str(nvm))
    node = make_tool(program_files / "nodejs" / "node.exe")

    assert fs.find("node") == LocatedTool(str(node), "standard")
    linked = make_tool(nvm / "node.exe")
    assert fs.find("node") == LocatedTool(str(linked), "standard")


def test_windows_variables_ignore_case(tmp_path: Path) -> None:
    """A ``dict`` copy of ``os.environ`` on Windows has upper-case names (``PROGRAMFILES``):
    Windows reads its variables whatever their case, and so does the lookup."""
    program_files = tmp_path / "Program Files"
    fs = Fs(
        tmp_path,
        "win32",
        {"PROGRAMFILES": str(program_files), "pathext": ".EXE", "AppData": str(tmp_path / "ad")},
    )
    node = make_tool(program_files / "nodejs" / "node.exe")
    make_tool(program_files / "nodejs" / "node.cmd")  # not in this PATHEXT

    assert fs.find("node") == LocatedTool(str(node), "standard")
    shim = make_tool(tmp_path / "ad" / "npm" / "gemini.exe")
    assert fs.find("gemini") == LocatedTool(str(shim), "standard")


def test_posix_variables_keep_their_case(tmp_path: Path) -> None:
    fs = Fs(tmp_path, "linux", {"nvm_dir": str(tmp_path / "nvm")})
    make_tool(tmp_path / "nvm" / "versions" / "node" / "v20.0.0" / "bin" / "node")

    assert fs.find("node") is None  # NVM_DIR, not nvm_dir


def test_windows_npm_prefix_and_home_fallback(tmp_path: Path) -> None:
    prefix = tmp_path / "prefix"
    fs = Fs(tmp_path, "win32", {"npm_config_prefix": str(prefix)})
    shim = make_tool(prefix / "codex.cmd")

    assert fs.find("codex") == LocatedTool(str(shim), "standard")
    # without USERPROFILE, the home folder stands in
    local = make_tool(fs.home / ".local" / "bin" / "claude.exe")
    assert fs.find("claude") == LocatedTool(str(local), "standard")


def test_windows_needs_no_execute_bit(tmp_path: Path) -> None:
    fs, folders = windows(tmp_path)
    tool = make_tool(folders["APPDATA"] / "npm" / "codex.cmd", executable=False)

    assert fs.find("codex") == LocatedTool(str(tool), "standard")


# ---------------------------------------------------------------- child_env


def test_child_env_prepends_the_tool_and_node_folders(tmp_path: Path) -> None:
    env = {"PATH": "/usr/bin:/bin", "OTHER": "kept"}

    result = child_env(
        "/opt/tools/gemini",
        env=env,
        which=lambda name: "/opt/node/bin/node" if name == "node" else None,
        platform="linux",
        home=tmp_path,
        root=tmp_path,
    )

    assert result["PATH"] == "/opt/tools:/opt/node/bin:/usr/bin:/bin"
    assert result["OTHER"] == "kept"
    assert env["PATH"] == "/usr/bin:/bin"  # the input is not changed


def test_child_env_keeps_folders_already_on_path(tmp_path: Path) -> None:
    result = child_env(
        "/usr/bin/codex",
        env={"PATH": "/usr/bin"},
        which=lambda name: "/usr/bin/node" if name == "node" else None,
        platform="linux",
        home=tmp_path,
        root=tmp_path,
    )

    assert result["PATH"] == "/usr/bin"


def test_child_env_without_node_or_path(tmp_path: Path) -> None:
    result = child_env(
        "/opt/x/claude", env={}, which=_nothing, platform="darwin", home=tmp_path, root=tmp_path
    )

    assert result["PATH"] == "/opt/x"


def test_child_env_ignores_a_relative_tool(tmp_path: Path) -> None:
    result = child_env(
        "claude",
        env={"PATH": "/bin"},
        which=_nothing,
        platform="linux",
        home=tmp_path,
        root=tmp_path,
    )

    assert result["PATH"] == "/bin"


def test_child_env_same_folder_once(tmp_path: Path) -> None:
    result = child_env(
        "/opt/node/bin/gemini",
        env={"PATH": "/bin"},
        which=lambda name: "/opt/node/bin/node" if name == "node" else None,
        platform="linux",
        home=tmp_path,
        root=tmp_path,
    )

    assert result["PATH"] == "/opt/node/bin:/bin"


def test_child_env_on_windows_uses_the_existing_path_key(tmp_path: Path) -> None:
    fs, folders = windows(tmp_path)
    node = make_tool(folders["LOCALAPPDATA"] / "Microsoft" / "WinGet" / "Links" / "node.exe")
    env = {**fs.env, "Path": "C:/Windows"}

    result = child_env(
        "C:\\tools\\claude.exe",
        env=env,
        which=_nothing,
        platform="win32",
        home=fs.home,
        root=fs.root,
    )

    # node was found in a standard location of this test machine's file system
    assert "PATH" not in result
    assert result["Path"] == f"C:\\tools;{node.parent};C:/Windows"


def test_child_env_follows_the_platforms_path_rules(tmp_path: Path) -> None:
    """Folders are split the way the target OS does it, whatever OS runs the code."""

    def path_of(tool: str, platform: str) -> str:
        env = child_env(
            tool, env={}, which=_nothing, platform=platform, home=tmp_path, root=tmp_path
        )
        return env[path_key(env, platform)]

    assert path_of("/opt/x/claude", "linux") == "/opt/x"
    assert path_of("C:/Users/ana/AppData/Roaming/npm/codex.cmd", "win32") == (
        "C:/Users/ana/AppData/Roaming/npm"
    )
    assert path_of("\\tools\\claude.exe", "win32") == "\\tools"  # rooted on the current drive
    assert path_of("C:claude.exe", "win32") == ""  # relative to the drive's working folder
    assert path_of("C:\\tools\\claude.exe", "linux") == ""  # no such absolute path on Linux


def test_child_env_defaults_to_our_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OBT_LOCATE_PROBE", "1")
    result = child_env("/opt/x/claude", which=_nothing)
    assert result["OBT_LOCATE_PROBE"] == "1"
    assert result[path_key(result)].split(os.pathsep)[0] == "/opt/x"


def test_path_key() -> None:
    assert path_key({"Path": "x"}, "win32") == "Path"
    assert path_key({}, "win32") == "PATH"
    assert path_key({"Path": "x"}, "linux") == "PATH"


# ---------------------------------------------------------------- credentials (ADR 0002)


def test_locating_claude_reads_nothing_under_dot_claude(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """``~/.claude/local/claude`` is only checked for existence: the credential guard sees no
    open, and no folder under ``~/.claude`` is listed."""
    home = tmp_path / "home"
    monkeypatch.setenv("HOME", str(home))  # the guard protects this home's ~/.claude
    tool = make_tool(home / ".claude" / "local" / "claude")
    (home / ".claude" / ".credentials.json").write_text("{}", encoding="utf-8")
    blocked = install_credential_guard(monkeypatch)
    listed: list[Path] = []
    real_iterdir = pathlib.Path.iterdir

    def recording_iterdir(self: Path) -> Iterator[Path]:
        listed.append(self)
        return real_iterdir(self)

    monkeypatch.setattr(pathlib.Path, "iterdir", recording_iterdir)

    found = find_cli("claude", which=_nothing, platform="linux", home=home, env={}, root=tmp_path)
    # this machine's own path rules: the tool's path is one of its files
    env = child_env(str(tool), env={}, which=_nothing, home=home)

    assert found == LocatedTool(str(tool), "standard")
    assert env["PATH"].startswith(str(tool.parent))
    assert blocked == []
    assert not any(".claude" in path.parts for path in listed)
