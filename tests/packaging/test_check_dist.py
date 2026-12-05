"""The packaging check (scripts/check_dist.py) on small hand-made wheels and sdists.

The real artifacts are checked by CI after `uv build` (`python scripts/check_dist.py dist/`);
these tests pin down what the check accepts and rejects.
"""

from __future__ import annotations

import io
import tarfile
import zipfile
from pathlib import Path

import pytest
from check_dist import check_dist_dir, check_sdist, check_wheel, main

VERSION = "1.2.3"
STATIC = "openbooktranslation/server/static"
INDEX = (
    '<!doctype html><html><head><link href="/_app/immutable/assets/0.abc.css" rel="stylesheet">'
    '<link rel="modulepreload" href="/_app/immutable/entry/start.xyz.js"></head></html>'
)
UI_FILES = {
    f"{STATIC}/index.html": INDEX,
    f"{STATIC}/_app/immutable/assets/0.abc.css": "body{}",
    f"{STATIC}/_app/immutable/entry/start.xyz.js": "export{}",
    f"{STATIC}/_app/immutable/assets/literata-latin.woff2": "font",
}
PACKAGE_FILES = {
    "openbooktranslation/__init__.py": "",
    "openbooktranslation/cli.py": "",
    "openbooktranslation/py.typed": "",
    "openbooktranslation/storage/migrations/0001_init.sql": "",
    "openbooktranslation/pipeline/presets/fast.yaml": "",
    "openbooktranslation/pipeline/presets/quality.yaml": "",
    "openbooktranslation/pipeline/prompts/translate.j2": "",
    "openbooktranslation/update_helper.py": "",
    **{
        f"openbooktranslation/assets/icons/openbooktranslation{suffix}": "icon"
        for suffix in (
            *(f"-{size}.png" for size in (16, 32, 48, 64, 128, 256, 512)),
            ".icns",
            ".ico",
        )
    },
}
ENTRY_POINTS = (
    "[console_scripts]\nobt = openbooktranslation.cli:app\n"
    "openbooktranslation = openbooktranslation.cli:app\n"
    "\n[gui_scripts]\nobt-app = openbooktranslation.cli:launch_gui\n"
)


def wheel_files(version: str = VERSION) -> dict[str, str]:
    info = f"openbooktranslation-{version}.dist-info"
    return {
        **PACKAGE_FILES,
        **UI_FILES,
        f"{info}/METADATA": (
            f"Metadata-Version: 2.4\nName: openbooktranslation\nVersion: {version}\n"
        ),
        f"{info}/entry_points.txt": ENTRY_POINTS,
    }


def sdist_files(version: str = VERSION) -> dict[str, str]:
    return {
        "PKG-INFO": f"Metadata-Version: 2.4\nName: openbooktranslation\nVersion: {version}\n",
        "pyproject.toml": "",
        "LICENSE": "",
        "README.md": "",
        "CHANGELOG.md": "",
        "scripts/hatch_build.py": "",
        "web/package.json": "{}",
        "web/pnpm-lock.yaml": "",
        "web/vite.config.ts": "",
        "web/src/main.tsx": "",
        **{f"src/{name}": text for name, text in {**PACKAGE_FILES, **UI_FILES}.items()},
    }


def write_wheel(path: Path, files: dict[str, str]) -> Path:
    with zipfile.ZipFile(path, "w") as wheel:
        for name, text in files.items():
            wheel.writestr(name, text)
    return path


def write_sdist(
    path: Path, files: dict[str, str], root: str = f"openbooktranslation-{VERSION}"
) -> Path:
    with tarfile.open(path, "w:gz") as sdist:
        for name, text in files.items():
            data = text.encode()
            info = tarfile.TarInfo(f"{root}/{name}")
            info.size = len(data)
            sdist.addfile(info, io.BytesIO(data))
    return path


def test_a_complete_wheel_passes(tmp_path: Path) -> None:
    wheel = write_wheel(tmp_path / "a.whl", wheel_files())

    assert check_wheel(wheel, VERSION) == []


def test_a_wheel_without_the_ui_fails(tmp_path: Path) -> None:
    files = {k: v for k, v in wheel_files().items() if "/static/" not in k}
    wheel = write_wheel(tmp_path / "a.whl", files)

    problems = check_wheel(wheel)

    assert f"missing {STATIC}/index.html" in problems
    assert any(p.startswith("missing UI scripts") for p in problems)
    assert any(p.startswith("missing UI styles") for p in problems)
    assert any(p.startswith("missing bundled fonts") for p in problems)


def test_a_wheel_whose_index_references_a_missing_asset_fails(tmp_path: Path) -> None:
    files = wheel_files()
    del files[f"{STATIC}/_app/immutable/entry/start.xyz.js"]
    files[f"{STATIC}/_app/immutable/chunks/other.js"] = ""
    wheel = write_wheel(tmp_path / "a.whl", files)

    assert check_wheel(wheel) == ["index.html references missing _app/immutable/entry/start.xyz.js"]


@pytest.mark.parametrize(
    "leak",
    [
        "web/package.json",
        f"{STATIC}/node_modules/x/index.js",
        "openbooktranslation/node_modules/x.js",
        "tests/conftest.py",
        "openbooktranslation/tests/test_x.py",
        "tests/fixtures/books/minimal-epub3/mimetype",
        "openbooktranslation/__pycache__/cli.cpython-312.pyc",
        "openbooktranslation/.env",
        "openbooktranslation/project.sqlite",
    ],
)
def test_a_wheel_with_leaked_files_fails(tmp_path: Path, leak: str) -> None:
    wheel = write_wheel(tmp_path / "a.whl", {**wheel_files(), leak: ""})

    assert check_wheel(wheel) == [f"unexpected file {leak}"]


def test_a_wheel_with_another_version_fails(tmp_path: Path) -> None:
    wheel = write_wheel(tmp_path / "a.whl", wheel_files("1.2.4.dev1"))

    assert check_wheel(wheel, VERSION) == ["wheel version is 1.2.4.dev1, expected 1.2.3"]
    assert check_wheel(wheel) == []


def test_a_wheel_without_the_console_scripts_fails(tmp_path: Path) -> None:
    files = wheel_files()
    files[f"openbooktranslation-{VERSION}.dist-info/entry_points.txt"] = "[console_scripts]\n"
    wheel = write_wheel(tmp_path / "a.whl", files)

    assert check_wheel(wheel) == [
        "missing console script 'obt'",
        "missing console script 'openbooktranslation'",
        "missing GUI script 'obt-app'",
    ]


def test_the_gui_script_must_be_a_gui_script(tmp_path: Path) -> None:
    files = wheel_files()
    files[f"openbooktranslation-{VERSION}.dist-info/entry_points.txt"] = (
        "[console_scripts]\nobt = a:b\nopenbooktranslation = a:b\nobt-app = a:c\n"
    )
    wheel = write_wheel(tmp_path / "a.whl", files)

    assert check_wheel(wheel) == ["missing GUI script 'obt-app'"]


def test_a_wheel_without_the_icons_or_the_update_helper_fails(tmp_path: Path) -> None:
    files = {
        k: v for k, v in wheel_files().items() if "/assets/" not in k and "update_helper" not in k
    }
    wheel = write_wheel(tmp_path / "a.whl", files)

    problems = check_wheel(wheel)

    assert "missing openbooktranslation/update_helper.py" in problems
    assert "missing openbooktranslation/assets/icons/openbooktranslation.icns" in problems
    assert "missing openbooktranslation/assets/icons/openbooktranslation.ico" in problems
    assert "missing openbooktranslation/assets/icons/openbooktranslation-512.png" in problems


def test_a_wheel_without_metadata_fails(tmp_path: Path) -> None:
    files = {k: v for k, v in wheel_files().items() if ".dist-info/" not in k}
    wheel = write_wheel(tmp_path / "a.whl", files)

    assert check_wheel(wheel) == ["the wheel must have exactly one .dist-info/METADATA"]


def test_a_complete_sdist_passes(tmp_path: Path) -> None:
    sdist = write_sdist(tmp_path / "a.tar.gz", sdist_files())

    assert check_sdist(sdist, VERSION) == []


def test_an_sdist_without_web_sources_or_ui_fails(tmp_path: Path) -> None:
    files = {
        k: v for k, v in sdist_files().items() if not k.startswith("web/") and "/static/" not in k
    }
    sdist = write_sdist(tmp_path / "a.tar.gz", files)

    problems = check_sdist(sdist)

    assert "missing web/package.json" in problems
    assert f"missing src/{STATIC}/index.html" in problems
    assert any(p.startswith("missing web sources") for p in problems)
    assert any(p.startswith("missing built UI scripts") for p in problems)


@pytest.mark.parametrize(
    "leak",
    [
        "web/node_modules/vite/package.json",
        "web/.svelte-kit/generated/root.js",
        "web/test-results/trace.zip",
        ".venv/bin/python",
        ".claude/settings.local.json",
        ".git/HEAD",
        "dist/old.whl",
        ".coverage",
        ".env",
    ],
)
def test_an_sdist_with_local_files_fails(tmp_path: Path, leak: str) -> None:
    sdist = write_sdist(tmp_path / "a.tar.gz", {**sdist_files(), leak: ""})

    assert check_sdist(sdist) == [f"unexpected file {leak}"]


def test_an_sdist_with_another_version_fails(tmp_path: Path) -> None:
    sdist = write_sdist(tmp_path / "a.tar.gz", sdist_files("0.0.1"))

    assert check_sdist(sdist, VERSION) == ["sdist version is 0.0.1, expected 1.2.3"]


def test_an_sdist_needs_a_single_top_folder(tmp_path: Path) -> None:
    sdist = tmp_path / "a.tar.gz"
    with tarfile.open(sdist, "w:gz") as archive:
        for root in ("one", "two"):
            info = tarfile.TarInfo(f"{root}/PKG-INFO")
            archive.addfile(info, io.BytesIO(b""))

    assert check_sdist(sdist) == ["the sdist must have a single top folder, found ['one', 'two']"]


def test_the_dist_folder_needs_one_wheel_and_one_sdist(tmp_path: Path) -> None:
    assert check_dist_dir(tmp_path) == [
        f"expected one wheel in {tmp_path}, found 0",
        f"expected one sdist in {tmp_path}, found 0",
    ]


def test_main_reports_problems_with_the_file_name(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    write_wheel(tmp_path / "pkg.whl", wheel_files())
    write_sdist(tmp_path / "pkg.tar.gz", sdist_files())

    assert main([str(tmp_path), "--version", VERSION]) == 0
    assert "OK" in capsys.readouterr().out

    assert main([str(tmp_path), "--version", "9.9.9"]) == 1
    err = capsys.readouterr().err
    assert "FAIL pkg.whl: wheel version is 1.2.3, expected 9.9.9" in err
    assert "FAIL pkg.tar.gz: sdist version is 1.2.3, expected 9.9.9" in err
