from __future__ import annotations

import logging
from pathlib import Path

import pytest

from openbooktranslation.logging import configure_logging, log_file_path, shutdown_logging


def _flush() -> None:
    for handler in logging.getLogger().handlers:
        handler.flush()


def test_log_file_is_created_in_data_dir(data_dir: Path) -> None:
    log_file = configure_logging("INFO", data_dir)

    assert log_file == data_dir / "logs" / "obt.log"
    assert log_file == log_file_path(data_dir)
    assert log_file.is_file()


def test_messages_are_written_to_the_log_file(data_dir: Path) -> None:
    log_file = configure_logging("INFO", data_dir)

    logging.getLogger("openbooktranslation.test").info("hello from the test")
    _flush()

    assert "hello from the test" in log_file.read_text(encoding="utf-8")


def test_level_is_respected(data_dir: Path) -> None:
    log_file = configure_logging("WARNING", data_dir)
    logger = logging.getLogger("openbooktranslation.test")

    logger.info("quiet info")
    logger.warning("loud warning")
    _flush()

    content = log_file.read_text(encoding="utf-8")
    assert "loud warning" in content
    assert "quiet info" not in content


def test_debug_level_lets_debug_through(data_dir: Path) -> None:
    log_file = configure_logging(logging.DEBUG, data_dir)

    logging.getLogger("openbooktranslation.test").debug("debug detail")
    _flush()

    assert "debug detail" in log_file.read_text(encoding="utf-8")


def test_logs_go_to_stderr(data_dir: Path, capsys: pytest.CaptureFixture[str]) -> None:
    configure_logging("INFO", data_dir)

    logging.getLogger("openbooktranslation.test").error("to stderr")

    captured = capsys.readouterr()
    assert "to stderr" in captured.err
    assert "to stderr" not in captured.out


def test_reconfiguring_replaces_handlers(data_dir: Path) -> None:
    configure_logging("INFO", data_dir)
    configure_logging("DEBUG", data_dir)

    owned = [h for h in logging.getLogger().handlers if getattr(h, "_obt_handler", False)]
    assert len(owned) == 2

    shutdown_logging()
    owned = [h for h in logging.getLogger().handlers if getattr(h, "_obt_handler", False)]
    assert owned == []


def test_unknown_level_is_rejected(data_dir: Path) -> None:
    with pytest.raises(ValueError, match="Unknown log level"):
        configure_logging("LOUD", data_dir)
