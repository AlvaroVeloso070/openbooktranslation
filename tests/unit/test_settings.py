from __future__ import annotations

from pathlib import Path

import pytest

from openbooktranslation import settings as settings_module
from openbooktranslation.pipeline.config import PipelineConfig
from openbooktranslation.settings import (
    DEFAULT_HOST,
    FileSettings,
    Settings,
    SettingsError,
    apply_file_settings,
    credential_paths,
    load_settings,
    load_settings_file,
    resolve_data_dir,
    save_settings_file,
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
    monkeypatch.setenv("USERPROFILE", str(tmp_path))  # what "~" means on Windows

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


# ------------------------------------------------------------------ E12: sources, new fields


def test_sources_say_where_each_value_came_from(
    platform_dir: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    (data_dir / "settings.yaml").write_text("host: 127.0.0.2\nport: 9000\n", encoding="utf-8")
    monkeypatch.setenv("OBT_PORT", "9100")

    settings = load_settings(data_dir, log_level="DEBUG")

    assert settings.source("data_dir") == "flag"
    assert settings.source("log_level") == "flag"
    assert settings.source("port") == "env"
    assert settings.source("host") == "file"
    assert settings.source("default_engine") == "default"
    assert (settings.host, settings.port, settings.log_level) == ("127.0.0.2", 9100, "DEBUG")


def test_the_data_dir_source_follows_its_precedence(
    platform_dir: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert load_settings().source("data_dir") == "default"
    monkeypatch.setenv("OBT_DATA_DIR", str(tmp_path / "env"))
    assert load_settings().source("data_dir") == "env"


def test_new_project_defaults_are_read_from_the_file(data_dir: Path) -> None:
    (data_dir / "settings.yaml").write_text(
        "default_engine: anthropic-api\n"
        "default_model: claude-sonnet-5-5\n"
        "default_target_language: pt-BR\n"
        "default_preset: quality\n"
        "pipeline_defaults:\n"
        "  engine: {effort: high}\n"
        "  stages: {translate: {chunk_tokens: 900}}\n",
        encoding="utf-8",
    )

    settings = load_settings(data_dir)

    assert settings.default_model == "claude-sonnet-5-5"
    assert settings.default_target_language == "pt-BR"
    assert settings.default_preset == "quality"
    assert settings.source("pipeline_defaults") == "file"
    assert settings.project_defaults() == {
        "engine": {"effort": "high", "id": "anthropic-api", "model": "claude-sonnet-5-5"},
        "stages": {"translate": {"chunk_tokens": 900}},
    }


def test_project_defaults_are_empty_by_default(data_dir: Path) -> None:
    assert load_settings(data_dir).project_defaults() == {}


@pytest.mark.parametrize(
    ("text", "fragment"),
    [
        ("default_engine: nope\n", "default_engine"),
        ("default_target_language: 'not a tag!'\n", "default_target_language"),
        ("default_preset: slow\n", "default_preset"),
        ("default_model: ''\n", "default_model"),
        ("pipeline_defaults: {stages: {translate: {chunk_tokens: 0}}}\n", "chunk_tokens"),
        ("pipeline_defaults: {stagez: {}}\n", "stagez"),
        ("pipeline_defaults: {target_language: de}\n", "not allowed"),
        ("pipeline_defaults: {engine: {id: fake}}\n", "engine.id"),
    ],
)
def test_invalid_new_fields_are_reported(data_dir: Path, text: str, fragment: str) -> None:
    (data_dir / "settings.yaml").write_text(text, encoding="utf-8")

    with pytest.raises(SettingsError, match="Invalid settings file") as info:
        load_settings(data_dir)
    assert fragment in str(info.value)


# ------------------------------------------------------------------ E15-1: engines.<id>.cli_path


def test_engine_cli_paths_come_from_settings_yaml(data_dir: Path) -> None:
    (data_dir / "settings.yaml").write_text(
        "engines:\n  codex-cli: {cli_path: /opt/codex/bin/codex}\n  gemini-cli: {}\n"
        "  claude-subscription: {cli_path: null}\n",
        encoding="utf-8",
    )

    settings = load_settings(data_dir)

    assert settings.cli_path("codex-cli") == "/opt/codex/bin/codex"
    assert settings.cli_path("gemini-cli") is None  # an empty entry is dropped
    assert settings.cli_path("claude-subscription") is None
    assert list(settings.engines) == ["codex-cli"]
    assert settings.source("engines") == "file"


def test_engine_cli_path_expands_the_home_folder_and_trims(
    data_dir: Path, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("USERPROFILE", str(tmp_path))  # what expanduser reads on Windows
    (data_dir / "settings.yaml").write_text(
        "engines:\n  claude-subscription: {cli_path: ' ~/bin/claude '}\n"
        "  gemini-cli: {cli_path: '  '}\n",
        encoding="utf-8",
    )

    settings = load_settings(data_dir)

    # Path() equality: on Windows `~/bin/claude` expands to `C:\\Users\\x/bin/claude`
    assert Path(settings.cli_path("claude-subscription") or "") == tmp_path / "bin" / "claude"
    assert settings.cli_path("gemini-cli") is None


@pytest.mark.parametrize(
    ("text", "fragment"),
    [
        ("engines: {codex-cli: {cli_path: bin/codex}}\n", "absolute path"),
        ('engines: {codex-cli: {cli_path: "/bin/co\\0dex"}}\n', "not a valid path"),
        ("engines: {codex-cli: {path: /bin/codex}}\n", "path"),
        ("engines: {ollama: {cli_path: /usr/bin/ollama}}\n", "runs no command-line tool"),
        ("engines: {nope: {cli_path: /usr/bin/nope}}\n", "Unknown engine 'nope'"),
    ],
)
def test_invalid_engine_settings_are_reported(data_dir: Path, text: str, fragment: str) -> None:
    (data_dir / "settings.yaml").write_text(text, encoding="utf-8")

    with pytest.raises(SettingsError, match="Invalid settings file") as info:
        load_settings(data_dir)
    assert fragment in str(info.value)


def test_engine_settings_round_trip_and_empty_ones_are_not_written(data_dir: Path) -> None:
    path = data_dir / "settings.yaml"
    with_path = FileSettings.model_validate({"engines": {"codex-cli": {"cli_path": "/x/codex"}}})

    save_settings_file(path, with_path)
    assert load_settings_file(path) == with_path
    assert "cli_path: /x/codex" in path.read_text(encoding="utf-8")

    save_settings_file(path, FileSettings.model_validate({"engines": {"codex-cli": {}}}))
    assert "engines" not in path.read_text(encoding="utf-8")


# ------------------------------------------------------------------ E12: the writer


def test_save_round_trips_only_the_values_that_are_set(data_dir: Path) -> None:
    path = data_dir / "settings.yaml"
    file_settings = FileSettings(
        default_engine="fake",
        max_upload_mb=50,
        pipeline_defaults={"output": {"ereader": {"page_numbers": "off"}}},
    )

    save_settings_file(path, file_settings)

    text = path.read_text(encoding="utf-8")
    assert text.startswith("# OpenBookTranslation settings")
    assert "host" not in text
    assert load_settings_file(path) == file_settings
    assert [p.name for p in data_dir.iterdir()] == ["settings.yaml"]  # no temp file left


def test_save_of_empty_settings_writes_only_the_header(data_dir: Path) -> None:
    path = data_dir / "settings.yaml"

    save_settings_file(path, FileSettings())

    assert load_settings_file(path) == FileSettings()
    assert path.read_text(encoding="utf-8").startswith("#")


def test_a_failed_write_leaves_the_old_file(
    data_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = data_dir / "settings.yaml"
    path.write_text("max_upload_mb: 10\n", encoding="utf-8")

    def broken_replace(_src: object, _dst: object) -> None:
        raise OSError("disk full")

    monkeypatch.setattr("openbooktranslation.pipeline.config.os.replace", broken_replace)
    with pytest.raises(OSError, match="disk full"):
        save_settings_file(path, FileSettings(max_upload_mb=20))

    assert path.read_text(encoding="utf-8") == "max_upload_mb: 10\n"
    assert [p.name for p in data_dir.iterdir()] == ["settings.yaml"]


@pytest.mark.parametrize(
    "style_prompt",
    [
        "sk-ant-api03-abcdefghijklmnopqrstuvwxyz",
        "token = abcdefghijkl",
        "AIzaSyA1234567890abcdefghijklmn",
    ],
)
def test_a_credential_value_is_never_written(data_dir: Path, style_prompt: str) -> None:
    path = data_dir / "settings.yaml"
    defaults = {"stages": {"translate": {"style_prompt": style_prompt}}}

    with pytest.raises(SettingsError, match="credential"):
        save_settings_file(path, FileSettings(pipeline_defaults=defaults))

    assert not path.exists()


def test_credential_paths_finds_names_and_values() -> None:
    data = {
        "api_key": "x",
        "auth-token": "y",
        "nested": {"password": "z", "list": ["fine", "sk-ant-0123456789abcdefghij"]},
        "chunk_tokens": 2000,
        "max_total_tokens": 10,
        "keep": "keep key terms; mind the token budget",
    }

    assert credential_paths(data) == ["api_key", "auth-token", "nested.password", "nested.list.1"]


def test_no_settings_field_looks_like_a_credential() -> None:
    names: list[str] = list(FileSettings.model_fields)
    schema = PipelineConfig.model_json_schema()
    for definition in [schema, *schema.get("$defs", {}).values()]:
        names.extend(definition.get("properties", {}))

    assert "chunk_tokens" in names
    assert credential_paths(dict.fromkeys(names, 0)) == []


def test_apply_file_settings_keeps_flag_and_env_values(
    data_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("OBT_LOG_LEVEL", "ERROR")
    settings = load_settings(data_dir)

    updated = apply_file_settings(settings, FileSettings(log_level="DEBUG", max_upload_mb=5))

    assert (updated.log_level, updated.source("log_level")) == ("ERROR", "env")
    assert (updated.max_upload_mb, updated.source("max_upload_mb")) == (5, "file")
    reset = apply_file_settings(updated, FileSettings())
    assert (reset.max_upload_mb, reset.source("max_upload_mb")) == (200, "default")


# ------------------------------------------------------------------ onboarding_completed (E15-6)


def _project(data_dir: Path, slug: str, *, db: bool = True) -> None:
    folder = data_dir / "projects" / slug
    folder.mkdir(parents=True)
    if db:
        (folder / "project.sqlite").write_bytes(b"")


def test_onboarding_is_not_completed_on_a_fresh_install(data_dir: Path) -> None:
    settings = load_settings(data_dir)

    assert settings.onboarding_completed is False
    assert settings.source("onboarding_completed") == "default"


def test_an_install_with_projects_counts_as_onboarded(data_dir: Path) -> None:
    _project(data_dir, "three-fables")

    assert load_settings(data_dir).onboarding_completed is True


def test_an_install_with_a_default_engine_counts_as_onboarded(data_dir: Path) -> None:
    (data_dir / "settings.yaml").write_text("default_engine: ollama\n", encoding="utf-8")

    assert load_settings(data_dir).onboarding_completed is True


def test_staging_trash_and_empty_folders_are_not_projects(data_dir: Path) -> None:
    _project(data_dir, ".staging-x1")
    _project(data_dir, ".trash-x2")
    _project(data_dir, "half-imported", db=False)
    (data_dir / "projects" / "stray.txt").write_text("", encoding="utf-8")

    assert load_settings(data_dir).onboarding_completed is False


def test_the_file_value_wins_over_the_upgrade_rule(data_dir: Path) -> None:
    _project(data_dir, "three-fables")
    path = data_dir / "settings.yaml"
    path.write_text("default_engine: fake\nonboarding_completed: false\n", encoding="utf-8")

    settings = load_settings(data_dir)
    assert settings.onboarding_completed is False
    assert settings.source("onboarding_completed") == "file"

    path.write_text("onboarding_completed: true\n", encoding="utf-8")
    assert load_settings(data_dir).onboarding_completed is True


def test_onboarding_completed_is_written_and_reapplied(data_dir: Path) -> None:
    path = data_dir / "settings.yaml"
    save_settings_file(path, FileSettings(onboarding_completed=True))

    assert "onboarding_completed: true" in path.read_text(encoding="utf-8")
    settings = load_settings(data_dir)
    assert apply_file_settings(settings, FileSettings()).onboarding_completed is False
    assert apply_file_settings(settings, load_settings_file(path)).onboarding_completed is True


# ------------------------------------------------------------------ window (ADR 0018)


def test_the_app_opens_in_its_own_window_by_default(data_dir: Path) -> None:
    settings = load_settings(data_dir)

    assert settings.window == "app"
    assert settings.source("window") == "default"


def test_window_comes_from_the_file(data_dir: Path) -> None:
    (data_dir / "settings.yaml").write_text("window: browser\n", encoding="utf-8")

    settings = load_settings(data_dir)

    assert settings.window == "browser"
    assert settings.source("window") == "file"


def test_an_unknown_window_mode_is_an_error(data_dir: Path) -> None:
    (data_dir / "settings.yaml").write_text("window: kiosk\n", encoding="utf-8")

    with pytest.raises(SettingsError, match="window"):
        load_settings(data_dir)
