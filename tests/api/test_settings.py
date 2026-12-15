"""App settings over the API (E12-2): read with sources, write settings.yaml, defaults applied
to new projects only."""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

import pytest
import yaml

from openbooktranslation.server import ServerOptions, create_app
from openbooktranslation.settings import Settings, load_settings

from .conftest import ORIGIN, SAMPLE_MD, Api, client_for


async def put(api: Api, body: dict[str, Any]) -> Any:
    return await api.client.put("/api/settings", json=body, headers={"Origin": ORIGIN})


def settings_file(api: Api) -> dict[str, Any]:
    text = (api.settings.data_dir / "settings.yaml").read_text(encoding="utf-8")
    return yaml.safe_load(text) or {}


async def upload(api: Api, **form: str) -> Any:
    files = {"file": ("book.md", SAMPLE_MD.encode(), "text/markdown")}
    return await api.client.post(
        "/api/projects", files=files, data=form, headers={"Origin": ORIGIN}
    )


async def test_get_reports_values_and_sources(api: Api) -> None:
    response = await api.client.get("/api/settings")

    assert response.status_code == 200
    assert response.json() == {
        "default_engine": None,
        "default_model": None,
        "default_target_language": None,
        "default_preset": None,
        "max_upload_mb": 200,
        "log_level": "INFO",
        "pipeline_defaults": {},
        "engines": {},
        "updates": {"auto": None, "last_check": None},
        "onboarding_completed": False,
        "window": "app",
        "overridden": [],
        "data_dir": {"value": str(api.settings.data_dir), "source": "default"},
        "host": {"value": "127.0.0.1", "source": "default"},
        "port": {"value": 0, "source": "default"},
        "restart_required": False,
    }


async def test_get_reports_flag_env_and_file_sources(
    data_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (data_dir / "settings.yaml").write_text("host: localhost\nmax_upload_mb: 9\n", "utf-8")
    monkeypatch.setenv("OBT_LOG_LEVEL", "debug")
    settings = load_settings(data_dir, port=8123)
    app = create_app(settings, options=ServerOptions(static_dir=None))
    async with client_for(app) as client:
        body = (await client.get("/api/settings")).json()

    assert body["data_dir"] == {"value": str(data_dir), "source": "flag"}
    assert body["port"] == {"value": 8123, "source": "flag"}
    assert body["host"] == {"value": "localhost", "source": "file"}
    assert body["max_upload_mb"] == 9
    assert (body["log_level"], body["overridden"]) == ("DEBUG", ["log_level"])


async def test_put_writes_the_file_and_round_trips(api: Api) -> None:
    body = {
        "default_engine": "fake",
        "default_model": "fake",
        "default_target_language": "de",
        "default_preset": "quality",
        "max_upload_mb": 50,
        "log_level": "warning",
        "pipeline_defaults": {
            "engine": {"effort": "high", "concurrency": 2},
            "output": {"ereader": {"page_numbers": "off"}},
        },
    }

    response = await put(api, body)

    assert response.status_code == 200, response.text
    out = response.json()
    assert out["log_level"] == "WARNING"
    assert out["restart_required"] is False
    assert {key: out[key] for key in body if key != "log_level"} == {
        key: value for key, value in body.items() if key != "log_level"
    }
    assert settings_file(api) == {**body, "log_level": "WARNING"}
    assert (await api.client.get("/api/settings")).json() == out
    reloaded = load_settings(api.settings.data_dir)
    assert reloaded.default_preset == "quality"
    assert reloaded.pipeline_defaults == body["pipeline_defaults"]
    assert [p.name for p in api.settings.data_dir.iterdir()] == ["settings.yaml"]


async def test_put_keeps_left_out_keys_and_resets_nulls(api: Api) -> None:
    (api.settings.data_dir / "settings.yaml").write_text(
        "host: 127.0.0.1\ndefault_engine: fake\nmax_upload_mb: 30\n", "utf-8"
    )

    response = await put(api, {"max_upload_mb": None, "default_model": "m"})

    assert response.status_code == 200
    assert settings_file(api) == {
        "host": "127.0.0.1",
        "default_engine": "fake",
        "default_model": "m",
    }
    assert response.json()["max_upload_mb"] == 200


async def test_unknown_keys_are_dropped(api: Api) -> None:
    response = await put(api, {"default_engine": "fake", "theme": "dark", "data_dir": "elsewhere"})

    assert response.status_code == 200
    assert settings_file(api) == {"default_engine": "fake"}
    assert response.json()["data_dir"]["value"] == str(api.settings.data_dir)


@pytest.mark.parametrize(
    ("body", "path"),
    [
        ({"default_engine": "nope"}, "default_engine"),
        ({"default_target_language": "not a tag"}, "default_target_language"),
        ({"default_preset": "slow"}, "default_preset"),
        ({"max_upload_mb": 0}, "max_upload_mb"),
        ({"log_level": "LOUD"}, "log_level"),
        ({"pipeline_defaults": {"stages": {"translate": {"chunk_tokens": 0}}}}, None),
        ({"pipeline_defaults": {"engine": {"model": "x"}}}, "pipeline_defaults.engine.model"),
        ({"pipeline_defaults": {"stagez": {}}}, "pipeline_defaults.stagez"),
        (
            {"pipeline_defaults": {"stages": {"review": {"engine": {"id": "gpt"}}}}},
            "pipeline_defaults.stages.review.engine.id",
        ),
        (
            {"pipeline_defaults": {"stages": {"analyze": {"engine": {"model": "m"}}}}},
            "pipeline_defaults.stages.analyze.engine.id",
        ),
    ],
)
async def test_invalid_input_is_a_422_with_field_paths(
    api: Api, body: dict[str, Any], path: str | None
) -> None:
    response = await put(api, body)

    assert response.status_code == 422
    error = response.json()["error"]
    assert error["code"] == "validation_error"
    paths = [field["path"] for field in error["fields"]]
    assert (path or "pipeline_defaults.stages.translate.chunk_tokens") in paths
    assert not (api.settings.data_dir / "settings.yaml").exists()


@pytest.mark.parametrize(
    "body",
    [
        {"pipeline_defaults": {"engine": {"api_key": "sk-ant-api03-0123456789abcdef"}}},
        {
            "pipeline_defaults": {
                "stages": {"translate": {"style_prompt": "sk-ant-api03-0123456789"}}
            }
        },
        {"default_model": "sk-ant-api03-0123456789abcdefgh"},
    ],
)
async def test_no_credential_can_be_written(api: Api, body: dict[str, Any]) -> None:
    response = await put(api, body)

    assert response.status_code == 422
    assert "sk-ant" not in response.text
    assert not (api.settings.data_dir / "settings.yaml").exists()


async def test_credential_like_unknown_keys_are_dropped(api: Api) -> None:
    response = await put(api, {"api_key": "sk-ant-api03-0123456789abcdef", "password": "hunter2"})

    assert response.status_code == 200
    assert settings_file(api) == {}
    assert "sk-ant" not in response.text


async def test_a_broken_settings_file_is_reported(api: Api) -> None:
    (api.settings.data_dir / "settings.yaml").write_text("bogus_key: 1\n", "utf-8")

    response = await put(api, {"default_engine": "fake"})

    assert response.status_code == 400
    assert response.json()["error"]["code"] == "invalid_config"


async def test_log_level_applies_at_once(api: Api) -> None:
    root = logging.getLogger()
    previous = root.level
    try:
        await put(api, {"log_level": "ERROR"})
        assert root.level == logging.ERROR
    finally:
        root.setLevel(previous)


async def test_max_upload_mb_applies_at_once(data_dir: Path) -> None:
    app = create_app(Settings(data_dir=data_dir), options=ServerOptions(static_dir=None))
    async with client_for(app) as client:
        await client.put("/api/settings", json={"max_upload_mb": 1}, headers={"Origin": ORIGIN})
        files = {"file": ("big.md", b"x" * (3 * 1024 * 1024), "text/markdown")}
        response = await client.post(
            "/api/projects", files=files, data={"target_language": "de"}, headers={"Origin": ORIGIN}
        )

    assert response.status_code == 413


async def test_pipeline_defaults_apply_to_new_projects_only(api: Api, tmp_path: Path) -> None:
    existing = await api.import_md(tmp_path)
    before = existing.paths.pipeline.read_text(encoding="utf-8")
    await put(
        api,
        {
            "default_engine": "fake",
            "default_model": "fake-model",
            "default_target_language": "de",
            "default_preset": "quality",
            "pipeline_defaults": {"stages": {"translate": {"chunk_tokens": 777}}},
        },
    )

    response = await upload(api)

    assert response.status_code == 201, response.text
    created = response.json()
    assert created["target_language"] == "de"
    assert created["engine"] == {"id": "fake", "model": "fake-model"}
    project = await api.store.open_project(created["slug"])
    config = project.load_pipeline()
    assert config.stages.translate.chunk_tokens == 777
    assert config.stages.review.enabled is True  # the quality preset
    assert existing.paths.pipeline.read_text(encoding="utf-8") == before


async def test_stage_engine_defaults_go_to_new_projects_and_null_resets_them(api: Api) -> None:
    # Settings, Models: the engines of the analysis and the review of new books.
    stages = {
        "analyze": {"engine": {"id": "fake", "model": "small"}},
        "review": {"engine": {"id": "fake", "model": "judge", "effort": "high"}},
    }
    saved = await put(
        api, {"default_target_language": "de", "pipeline_defaults": {"stages": stages}}
    )
    assert saved.json()["pipeline_defaults"] == {"stages": stages}

    created = await upload(api, preset="quality")

    assert created.status_code == 201, created.text
    config = (await api.store.open_project(created.json()["slug"])).load_pipeline()
    assert config.stages.analyze.engine is not None
    assert (config.stages.analyze.engine.id, config.stages.analyze.engine.model) == (
        "fake",
        "small",
    )
    assert config.stages.review.engine is not None
    assert config.stages.review.engine.effort == "high"

    # `null` is "same as translation"; it is kept as written and gives no stage engine.
    cleared = {"analyze": {"engine": None}, "review": {"engine": None}}
    saved = await put(api, {"pipeline_defaults": {"stages": cleared}})
    assert saved.status_code == 200, saved.text
    assert saved.json()["pipeline_defaults"] == {"stages": cleared}
    again = await upload(api, preset="quality")
    config = (await api.store.open_project(again.json()["slug"])).load_pipeline()
    assert config.stages.analyze.engine is None
    assert config.stages.review.engine is None

    # A reset removes the keys (the panel writes the defaults without them).
    saved = await put(api, {"pipeline_defaults": {}})
    assert saved.json()["pipeline_defaults"] == {}


async def test_default_style_instructions_go_to_new_projects(api: Api) -> None:
    # Settings, Translation: the style instructions new books get; each book can change them.
    await put(
        api,
        {
            "default_target_language": "de",
            "pipeline_defaults": {"stages": {"translate": {"style_prompt": "Plain modern prose."}}},
        },
    )

    response = await upload(api, preset="quality")

    assert response.status_code == 201, response.text
    project = await api.store.open_project(response.json()["slug"])
    assert project.load_pipeline().stages.translate.style_prompt == "Plain modern prose."


async def test_the_form_wins_over_the_defaults(api: Api) -> None:
    await put(api, {"default_target_language": "de", "default_preset": "quality"})

    response = await upload(api, target_language="fr", preset="fast")

    assert response.status_code == 201
    project = await api.store.open_project(response.json()["slug"])
    config = project.load_pipeline()
    assert (config.target_language, config.stages.review.enabled) == ("fr", False)


async def test_an_import_without_any_target_language_is_a_422(api: Api) -> None:
    response = await upload(api)

    assert response.status_code == 422
    assert response.json()["error"]["fields"][0]["path"] == "target_language"


async def test_cross_origin_put_is_refused(api: Api) -> None:
    response = await api.client.put(
        "/api/settings", json={"default_engine": "fake"}, headers={"Origin": "http://evil.test"}
    )

    assert response.status_code == 403
    assert not (api.settings.data_dir / "settings.yaml").exists()


async def test_onboarding_completed_is_saved_and_reset(api: Api) -> None:
    assert (await api.client.get("/api/settings")).json()["onboarding_completed"] is False

    done = await put(api, {"onboarding_completed": True})

    assert done.status_code == 200, done.text
    assert done.json()["onboarding_completed"] is True
    assert settings_file(api) == {"onboarding_completed": True}
    assert load_settings(api.settings.data_dir).onboarding_completed is True
    # Choosing an engine elsewhere keeps it; null removes it from the file again.
    await put(api, {"default_engine": "fake"})
    assert settings_file(api)["onboarding_completed"] is True
    reset = await put(api, {"onboarding_completed": None, "default_engine": None})
    assert reset.json()["onboarding_completed"] is False
    assert "onboarding_completed" not in settings_file(api)


async def test_window_is_saved_and_reset(api: Api) -> None:
    response = await put(api, {"window": "browser"})

    assert response.status_code == 200, response.text
    assert response.json()["window"] == "browser"
    assert settings_file(api) == {"window": "browser"}
    assert load_settings(api.settings.data_dir).window == "browser"
    reset = await put(api, {"window": None})
    assert reset.json()["window"] == "app"
    assert "window" not in settings_file(api)


async def test_an_unknown_window_mode_is_refused(api: Api) -> None:
    response = await put(api, {"window": "fullscreen"})

    assert response.status_code == 422
    assert not (api.settings.data_dir / "settings.yaml").exists()


async def test_an_upgraded_install_with_projects_is_not_onboarded_again(
    api: Api, tmp_path: Path
) -> None:
    await api.import_md(tmp_path)

    response = await put(api, {"max_upload_mb": 10})

    assert response.json()["onboarding_completed"] is True
    assert "onboarding_completed" not in settings_file(api)
