"""``obt embeddings list`` and ``obt embeddings pull`` (E17), without network."""

from __future__ import annotations

from pathlib import Path

import pytest
from typer.testing import CliRunner

from openbooktranslation.cli import app
from openbooktranslation.embeddings import onnx
from openbooktranslation.embeddings.errors import EmbeddingModelError
from openbooktranslation.embeddings.onnx import ONNX_MODELS, OnnxModelSpec

runner = CliRunner()


@pytest.fixture(autouse=True)
def models(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Path:
    monkeypatch.setenv(onnx.ENV_MODELS_DIR, str(tmp_path))
    return tmp_path


def fake_download(fail: bool = False):
    calls: list[str] = []

    async def download(spec: OnnxModelSpec, root: Path, *, progress=None, **_: object) -> None:
        calls.append(spec.name)
        if fail:
            raise EmbeddingModelError("the download broke")
        if progress is not None:
            for done in (0, spec.size // 2, spec.size):
                progress(done, spec.size)
        folder = root / spec.name
        folder.mkdir(parents=True, exist_ok=True)
        for file in (spec.model, spec.tokenizer):
            with (folder / Path(file.path).name).open("wb") as handle:
                handle.truncate(file.size)

    return download, calls


def test_list_shows_every_model_and_the_folder(models: Path) -> None:
    result = runner.invoke(app, ["embeddings", "list"])

    assert result.exit_code == 0, result.output
    assert "paraphrase-multilingual-minilm-l12-v2 (default): Apache-2.0" in result.output
    assert "multilingual-e5-small: MIT" in result.output
    assert "not downloaded" in result.output
    assert str(models) in result.output


def test_pull_downloads_then_says_it_is_there(
    monkeypatch: pytest.MonkeyPatch, models: Path
) -> None:
    download, calls = fake_download()
    monkeypatch.setattr(onnx, "download_model", download)

    result = runner.invoke(app, ["embeddings", "pull"])

    assert result.exit_code == 0, result.output
    assert calls == ["paraphrase-multilingual-minilm-l12-v2"]
    assert "0%" in result.output
    assert "50%" in result.output
    assert "100%" in result.output
    assert "Done:" in result.output

    again = runner.invoke(app, ["embeddings", "pull", "paraphrase-multilingual-minilm-l12-v2"])
    assert "already downloaded" in again.output
    assert calls == ["paraphrase-multilingual-minilm-l12-v2"]
    assert (
        "paraphrase-multilingual-minilm-l12-v2 (default): Apache-2.0, 127 MB, downloaded"
        in runner.invoke(app, ["embeddings", "list"]).output
    )


def test_pull_refuses_unknown_models() -> None:
    result = runner.invoke(app, ["embeddings", "pull", "nope"])

    assert result.exit_code == 2
    assert "Unknown in-process embedding model" in result.output


def test_pull_reports_a_failed_download(monkeypatch: pytest.MonkeyPatch) -> None:
    download, _ = fake_download(fail=True)
    monkeypatch.setattr(onnx, "download_model", download)

    result = runner.invoke(app, ["embeddings", "pull", "multilingual-e5-small"])

    assert result.exit_code == 1
    assert "the download broke" in result.output
    assert set(ONNX_MODELS) >= {"multilingual-e5-small"}
