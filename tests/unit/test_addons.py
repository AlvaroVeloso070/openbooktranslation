"""One-click add-ons and restarts (ADR 0019): uv's receipt is rebuilt with the extra added, and
the update helper is started to install it (or only to restart) once the app has exited."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

import pytest

from openbooktranslation import addons, updates
from openbooktranslation.addons import Receipt, Requirement

PLAIN = """
[tool]
requirements = [{ name = "openbooktranslation" }]
python = "3.12"
entrypoints = [
    { name = "obt", install-path = "/home/u/.local/bin/obt", from = "openbooktranslation" },
]
"""


def test_a_plain_receipt() -> None:
    receipt = addons.parse_receipt(PLAIN)

    assert receipt == Receipt(main=Requirement("openbooktranslation"), python="3.12")
    assert receipt is not None
    args = addons.install_args(receipt, "embed")
    assert args == addons.InstallArgs("openbooktranslation[embed]", "3.12", ())


def test_existing_extras_the_specifier_and_with_requirements_are_kept() -> None:
    receipt = addons.parse_receipt(
        """
[tool]
requirements = [
    { name = "rich" },
    { name = "OpenBookTranslation", extras = ["pdf", "qa"], specifier = ">=0.3" },
    { name = "httpx", specifier = ">=1", marker = "sys_platform == 'linux'" },
]
"""
    )

    assert receipt is not None
    args = addons.install_args(receipt, "embed")
    assert args.spec == "OpenBookTranslation[embed,pdf,qa]>=0.3"
    assert args.python is None
    assert args.with_requirements == ("rich", "httpx>=1 ; sys_platform == 'linux'")
    assert addons.install_args(receipt, "pdf").spec == "OpenBookTranslation[pdf,qa]>=0.3"


@pytest.mark.parametrize(
    "text",
    [
        "{broken",
        "[other]\n",
        "[tool]\nrequirements = 'openbooktranslation'\n",
        '[tool]\nrequirements = [{ name = "rich" }]\n',
        '[tool]\nrequirements = ["openbooktranslation"]\n',
        '[tool]\nrequirements = [{ name = "" }]\n',
        '[tool]\nrequirements = [{ name = "openbooktranslation", extras = "embed" }]\n',
        '[tool]\nrequirements = [{ name = "openbooktranslation", extras = [1] }]\n',
        '[tool]\nrequirements = [{ name = "openbooktranslation", specifier = 3 }]\n',
        '[tool]\nrequirements = [{ name = "openbooktranslation", marker = 3 }]\n',
        # Another source than the package index: left alone.
        '[tool]\nrequirements = [{ name = "openbooktranslation", directory = "/src/obt" }]\n',
        '[tool]\nrequirements = [{ name = "openbooktranslation", editable = "/src/obt" }]\n',
        '[tool]\nrequirements = [{ name = "openbooktranslation", git = "https://x/obt" }]\n',
        '[tool]\nrequirements = [{ name = "openbooktranslation", url = "https://x/o.whl" }]\n',
        '[tool]\nrequirements = [{ name = "openbooktranslation" }, { name = "x", path = "/x" }]\n',
        '[tool]\nrequirements = [{ name = "openbooktranslation" }]\n'
        'constraints = [{ name = "numpy", specifier = "<3" }]\n',
    ],
)
def test_receipts_that_cannot_be_rebuilt(text: str) -> None:
    assert addons.parse_receipt(text) is None


def test_read_receipt(tmp_path: Path) -> None:
    assert addons.read_receipt(tmp_path) is None
    addons.receipt_path(tmp_path).write_text(PLAIN, encoding="utf-8")
    assert addons.read_receipt(tmp_path) == addons.parse_receipt(PLAIN)
    assert addons.receipt_path().parent == Path(addons.sys.prefix)


def test_can_install(tmp_path: Path) -> None:
    uv = tmp_path / "uv"
    uv.write_text("", encoding="utf-8")
    info = updates.InstallInfo(method="uv-tool", uv_path=str(uv), installed_at=datetime.now(UTC))
    receipt = addons.parse_receipt(PLAIN)

    assert addons.can_install("uv-tool", info, receipt)
    assert not addons.can_install("uv-tool", info, None)
    assert not addons.can_install("other", info, receipt)
    assert not addons.can_install("uv-tool", None, receipt)


def test_installed_asks_each_addon(monkeypatch: pytest.MonkeyPatch) -> None:
    from openbooktranslation.embeddings import onnx
    from openbooktranslation.formats import pdf

    monkeypatch.setattr(onnx, "embed_extra_available", lambda: True)
    monkeypatch.setattr(pdf, "docling_available", lambda: False)

    assert addons.installed("embed") is True
    assert addons.installed("pdf") is False


def test_start_addon_install(data_dir: Path, tmp_path: Path) -> None:
    spawned: list[list[str]] = []
    receipt = addons.parse_receipt(PLAIN)
    assert receipt is not None

    command = addons.start_addon_install(
        "embed",
        uv_path="/bin/uv",
        receipt=receipt,
        data_dir=data_dir,
        relaunch=["/bin/obt", "launch"],
        current="0.3.0",
        wait_pid=77,
        spawn=lambda cmd: spawned.append(list(cmd)),
        temp_root=tmp_path,
    )

    assert spawned == [command]
    assert command[1:2] == ["-I"]
    assert command[3] == "addon"
    rest = command[4:]
    assert rest[rest.index("--uv") + 1] == "/bin/uv"
    assert rest[rest.index("--addon") + 1] == "embed"
    assert rest[rest.index("--spec") + 1] == "openbooktranslation[embed]"
    assert rest[rest.index("--python") + 1] == "3.12"
    assert rest[rest.index("--wait-pid") + 1] == "77"
    assert rest[rest.index("--result") + 1] == str(data_dir / "run" / "update-result.json")
    assert rest[rest.index("--old-version") + 1] == "0.3.0"
    assert rest[rest.index("--") + 1 :] == ["/bin/obt", "launch"]
    assert Path(command[2]).parent.parent == tmp_path  # copied out of the package


def test_start_addon_install_with_requirements(data_dir: Path, tmp_path: Path) -> None:
    receipt = Receipt(main=Requirement("openbooktranslation"), others=(Requirement("rich"),))

    command = addons.start_addon_install(
        "pdf",
        uv_path="/bin/uv",
        receipt=receipt,
        data_dir=data_dir,
        relaunch=["/bin/obt"],
        current="0.3.0",
        spawn=lambda _cmd: None,
        temp_root=tmp_path,
    )

    assert command[command.index("--with") + 1] == "rich"
    assert "--python" not in command
    assert command[command.index("--wait-pid") + 1] == str(addons.os.getpid())


def test_start_restart(data_dir: Path, tmp_path: Path) -> None:
    spawned: list[list[str]] = []

    command = addons.start_restart(
        data_dir=data_dir,
        relaunch=["/bin/obt", "launch"],
        wait_pid=5,
        spawn=lambda cmd: spawned.append(list(cmd)),
        temp_root=tmp_path,
    )

    assert spawned == [command]
    assert command[3] == "restart"
    assert "--uv" not in command
    assert "--result" not in command
    assert command[command.index("--log") + 1] == str(data_dir / "logs" / "restart.log")
    assert command[command.index("--") + 1 :] == ["/bin/obt", "launch"]
