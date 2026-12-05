"""Pipeline configuration and glossary: read, validated update, persistence to YAML."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
import yaml

from .conftest import Api


async def test_get_pipeline_returns_the_yaml_contents(api: Api, tmp_path: Path) -> None:
    project = await api.import_md(tmp_path)

    response = await api.client.get(f"/api/projects/{project.slug}/pipeline")

    assert response.status_code == 200
    assert response.json() == project.load_pipeline().model_dump(mode="json")


async def test_a_valid_put_persists_to_yaml(api: Api, tmp_path: Path) -> None:
    project = await api.import_md(tmp_path)
    config = (await api.client.get(f"/api/projects/{project.slug}/pipeline")).json()
    config["target_language"] = "es"
    config["stages"]["translate"]["chunk_tokens"] = 500
    config["stages"]["translate"]["style_prompt"] = "keep it formal"

    response = await api.client.put(f"/api/projects/{project.slug}/pipeline", json=config)

    assert response.status_code == 200
    assert response.json() == config
    on_disk: dict[str, Any] = yaml.safe_load(project.paths.pipeline.read_text(encoding="utf-8"))
    assert on_disk["stages"]["translate"]["chunk_tokens"] == 500
    assert on_disk["stages"]["translate"]["style_prompt"] == "keep it formal"
    # Languages are mirrored into the project row.
    assert (await project.repo.project_info()).target_language == "es"


@pytest.mark.parametrize(
    ("change", "path"),
    [
        (
            lambda c: c["stages"]["translate"].update(chunk_tokens=0),
            "stages.translate.chunk_tokens",
        ),
        (lambda c: c["engine"].update(concurrency=99), "engine.concurrency"),
        (lambda c: c["engine"].update(id="gpt-9"), "engine.id"),
        (lambda c: c.update(target_language="not a tag"), "target_language"),
        (lambda c: c["stages"]["translate"].update(chunk_token=10), "stages.translate.chunk_token"),
        (lambda c: c.pop("target_language"), "target_language"),
        (lambda c: c.update(version=2), "version"),
    ],
)
async def test_an_invalid_put_is_a_422_with_field_paths(
    api: Api, tmp_path: Path, change: Any, path: str
) -> None:
    project = await api.import_md(tmp_path)
    before = project.paths.pipeline.read_text(encoding="utf-8")
    config = (await api.client.get(f"/api/projects/{project.slug}/pipeline")).json()
    change(config)

    response = await api.client.put(f"/api/projects/{project.slug}/pipeline", json=config)

    assert response.status_code == 422
    error = response.json()["error"]
    assert error["code"] == "validation_error"
    assert path in [field["path"] for field in error["fields"]]
    assert path in error["message"]
    assert project.paths.pipeline.read_text(encoding="utf-8") == before


async def test_an_unknown_key_is_reported_as_such(api: Api, tmp_path: Path) -> None:
    project = await api.import_md(tmp_path)
    config = (await api.client.get(f"/api/projects/{project.slug}/pipeline")).json()
    config["engine"]["temperature"] = 0.2

    response = await api.client.put(f"/api/projects/{project.slug}/pipeline", json=config)

    [field] = response.json()["error"]["fields"]
    assert field == {
        "path": "engine.temperature",
        "message": "unknown key",
        "type": "extra_forbidden",
    }


async def test_an_output_format_the_source_cannot_have_is_a_422(api: Api, tmp_path: Path) -> None:
    project = await api.import_md(tmp_path)
    config = (await api.client.get(f"/api/projects/{project.slug}/pipeline")).json()
    config["output"]["format"] = "epub"

    response = await api.client.put(f"/api/projects/{project.slug}/pipeline", json=config)

    assert response.status_code == 422
    [field] = response.json()["error"]["fields"]
    assert field["path"] == "output.format"
    assert "valid: md, pdf" in field["message"]


async def test_pdf_output_and_its_options_round_trip(api: Api, tmp_path: Path) -> None:
    project = await api.import_md(tmp_path)
    url = f"/api/projects/{project.slug}/pipeline"
    config = (await api.client.get(url)).json()
    assert config["output"]["pdf"] == {"page_size": "a5", "toc": True}
    config["output"]["format"] = "pdf"
    config["output"]["pdf"] = {"page_size": "6x9in", "toc": False}

    response = await api.client.put(url, json=config)

    assert response.status_code == 200
    assert response.json() == config
    assert (await api.client.get(url)).json()["output"]["pdf"]["page_size"] == "6x9in"
    on_disk: dict[str, Any] = yaml.safe_load(project.paths.pipeline.read_text(encoding="utf-8"))
    assert on_disk["output"]["format"] == "pdf"
    assert on_disk["output"]["pdf"] == {"page_size": "6x9in", "toc": False}

    config["output"]["pdf"]["page_size"] = "b5"
    refused = await api.client.put(url, json=config)
    assert refused.status_code == 422
    assert "output.pdf.page_size" in [f["path"] for f in refused.json()["error"]["fields"]]


async def test_a_broken_pipeline_file_is_reported(api: Api, tmp_path: Path) -> None:
    project = await api.import_md(tmp_path)
    project.paths.pipeline.write_text("version: [", encoding="utf-8")

    response = await api.client.get(f"/api/projects/{project.slug}/pipeline")

    assert response.status_code == 400
    assert response.json()["error"]["code"] == "invalid_config"


# ---------------------------------------------------------------- glossary


async def test_the_glossary_starts_empty(api: Api, tmp_path: Path) -> None:
    project = await api.import_md(tmp_path)

    response = await api.client.get(f"/api/projects/{project.slug}/glossary")

    assert response.json() == {"entries": []}


async def test_a_valid_glossary_put_persists(api: Api, tmp_path: Path) -> None:
    project = await api.import_md(tmp_path)
    entries = [
        {"term": "Alpha", "translation": "Alfa", "note": "a name"},
        {"term": "Beta", "translation": "Beta", "note": ""},
    ]

    response = await api.client.put(
        f"/api/projects/{project.slug}/glossary", json={"entries": entries}
    )

    assert response.status_code == 200
    # Entries written by hand get the E07 defaults: no kind, source "user".
    expected = {"entries": [entry | {"kind": None, "source": "user"} for entry in entries]}
    assert response.json() == expected
    assert [entry.term for entry in project.load_glossary()] == ["Alpha", "Beta"]
    assert (await api.client.get(f"/api/projects/{project.slug}/glossary")).json() == expected


@pytest.mark.parametrize(
    ("entries", "path"),
    [
        ([{"term": "", "translation": "x"}], "entries.0.term"),
        ([{"term": "a", "translation": "x", "color": "red"}], "entries.0.color"),
        ([{"translation": "x"}], "entries.0.term"),
        (
            [{"term": "Alpha", "translation": "a"}, {"term": "alpha", "translation": "b"}],
            "entries.1.term",
        ),
    ],
)
async def test_an_invalid_glossary_is_a_422(
    api: Api, tmp_path: Path, entries: list[dict[str, str]], path: str
) -> None:
    project = await api.import_md(tmp_path)

    response = await api.client.put(
        f"/api/projects/{project.slug}/glossary", json={"entries": entries}
    )

    assert response.status_code == 422
    assert [f["path"] for f in response.json()["error"]["fields"]] == [path]
    assert project.load_glossary() == []
