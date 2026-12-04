from __future__ import annotations

from pathlib import Path

import pytest

from openbooktranslation import settings as settings_module
from openbooktranslation.settings import (
    DEFAULT_HOST,
    Settings,
    SettingsError,
    load_settings,
    resolve_data_dir,
)


@pytest.fixture
def platform_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Point the platformdirs default at a temporary directory."""
    path = tmp_path / "platform-default"

    def fake_user_data_dir(_appname: str) -> str:
        return str(path)

    monkeypatch.setattr(settings_module.platformdirs, "user_data_dir", fake_user_data_dir)
    return path


# ------------------------------------------------------------------ data_dir precedence


def test_data_dir_defaults_to_platformdirs(platform_dir: Path) -> None:
    assert resolve_data_dir() == platform_dir
    assert load_settings().data_dir == platform_dir


def test_env_var_overrides_platformdirs(
    platform_dir: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    env_dir = tmp_path / "from-env"
    monkeypatch.setenv("OBT_DATA_DIR", str(env_dir))

    assert resolve_data_dir() == env_dir
    assert load_settings().data_dir == env_dir


def test_flag_overrides_env_var(
    platform_dir: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    flag_dir = tmp_path / "from-flag"
    monkeypatch.setenv("OBT_DATA_DIR", str(tmp_path / "from-env"))

    assert resolve_data_dir(flag_dir) == flag_dir
    assert load_settings(flag_dir).data_dir == flag_dir


def test_empty_env_var_is_ignored(platform_dir: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OBT_DATA_DIR", "")

    assert resolve_data_dir() == platform_dir


def test_explicit_env_mapping_is_used_instead_of_os_environ(platform_dir: Path) -> None:
    assert resolve_data_dir(env={"OBT_DATA_DIR": "/srv/obt"}) == Path("/srv/obt")


def test_data_dir_expands_user(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv("HOME", str(tmp_path))

    assert resolve_data_dir("~/books") == tmp_path / "books"


# ------------------------------------------------------------------ defaults


def test_defaults(data_dir: Path) -> None:
    settings = load_settings(data_dir)

    assert settings.host == "127.0.0.1"
    assert settings.host == DEFAULT_HOST
    assert settings.port == 0
    assert settings.log_level == "INFO"
    assert settings.settings_file == data_dir / "settings.yaml"
    assert settings.logs_dir == data_dir / "logs"


def test_model_default_host_is_loopback(tmp_path: Path) -> None:
    assert Settings(data_dir=tmp_path).host == "127.0.0.1"


# ------------------------------------------------------------------ settings.yaml


def test_settings_yaml_is_optional(data_dir: Path) -> None:
    assert not (data_dir / "settings.yaml").exists()

    assert load_settings(data_dir).port == 0


def test_settings_yaml_values_are_applied(data_dir: Path) -> None:
    (data_dir / "settings.yaml").write_text("log_level: debug\nport: 8765\n", encoding="utf-8")

    settings = load_settings(data_dir)

    assert settings.log_level == "DEBUG"
    assert settings.port == 8765
    assert settings.host == "127.0.0.1"


def test_default_engine_comes_from_settings_yaml(data_dir: Path) -> None:
    assert load_settings(data_dir).default_engine is None
    (data_dir / "settings.yaml").write_text("default_engine: fake\n", encoding="utf-8")

    assert load_settings(data_dir).default_engine == "fake"


def test_max_upload_mb_comes_from_settings_yaml(data_dir: Path) -> None:
    assert load_settings(data_dir).max_upload_mb == 200
    (data_dir / "settings.yaml").write_text("max_upload_mb: 50\n", encoding="utf-8")

    assert load_settings(data_dir).max_upload_mb == 50

    (data_dir / "settings.yaml").write_text("max_upload_mb: 0\n", encoding="utf-8")
    with pytest.raises(SettingsError, match="max_upload_mb"):
        load_settings(data_dir)


def test_empty_settings_yaml_is_accepted(data_dir: Path) -> None:
    (data_dir / "settings.yaml").write_text("", encoding="utf-8")

    assert load_settings(data_dir).log_level == "INFO"


def test_invalid_settings_yaml_value_raises_clear_error(data_dir: Path) -> None:
    settings_file = data_dir / "settings.yaml"
    settings_file.write_text("port: not-a-number\n", encoding="utf-8")

    with pytest.raises(SettingsError) as exc_info:
        load_settings(data_dir)

    message = str(exc_info.value)
    assert str(settings_file) in message
    assert "port" in message


def test_unknown_settings_yaml_key_raises_clear_error(data_dir: Path) -> None:
    (data_dir / "settings.yaml").write_text("colour: blue\n", encoding="utf-8")

    with pytest.raises(SettingsError, match="colour"):
        load_settings(data_dir)


def test_malformed_settings_yaml_raises_clear_error(data_dir: Path) -> None:
    (data_dir / "settings.yaml").write_text("port: [unclosed\n", encoding="utf-8")

    with pytest.raises(SettingsError, match="not valid YAML"):
        load_settings(data_dir)


def test_non_mapping_settings_yaml_raises_clear_error(data_dir: Path) -> None:
    (data_dir / "settings.yaml").write_text("- a\n- b\n", encoding="utf-8")

    with pytest.raises(SettingsError, match="expected a mapping"):
        load_settings(data_dir)


# ------------------------------------------------------------------ overrides


def test_env_overrides_settings_yaml(data_dir: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    (data_dir / "settings.yaml").write_text("port: 8765\nlog_level: ERROR\n", encoding="utf-8")
    monkeypatch.setenv("OBT_PORT", "9000")
    monkeypatch.setenv("OBT_LOG_LEVEL", "warning")
    monkeypatch.setenv("OBT_HOST", "localhost")

    settings = load_settings(data_dir)

    assert settings.port == 9000
    assert settings.log_level == "WARNING"
    assert settings.host == "localhost"


def test_arguments_override_env(data_dir: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OBT_PORT", "9000")

    settings = load_settings(data_dir, port=9100, log_level="debug", host="127.0.0.2")

    assert settings.port == 9100
    assert settings.log_level == "DEBUG"
    assert settings.host == "127.0.0.2"


def test_invalid_env_value_raises_clear_error(
    data_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("OBT_PORT", "99999")

    with pytest.raises(SettingsError, match="port"):
        load_settings(data_dir)
