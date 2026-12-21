"""Probes: evaluation, YAML loading, and the checked-in probe files and manifest."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from openbooktranslation.evaluation.probes import (
    Probe,
    ProbeFileError,
    evaluate_probe,
    evaluate_probes,
    load_manifest,
    load_probes,
    parse_probes,
)

SAMPLES = Path(__file__).resolve().parents[3] / "scripts" / "quality_samples"


def probe(block_id: str = "b1", **kwargs: object) -> Probe:
    return Probe.model_validate({"id": "p", "block_id": block_id, **kwargs})


def test_must_match_and_must_not_match_on_one_block() -> None:
    p = probe(must_match=["^— "], must_not_match=["pannikh"])
    assert evaluate_probe(p, {"b1": "— Olá, disse ele."}).passed
    missing = evaluate_probe(p, {"b1": "Olá."})
    assert not missing.passed
    assert "missing" in missing.failures[0]
    found = evaluate_probe(p, {"b1": "— o pannikhida"})
    assert not found.passed
    assert "found" in found.failures[0]
    assert "pannikh" in found.failures[0]


def test_a_block_that_was_not_translated_fails() -> None:
    result = evaluate_probe(probe("b9", must_match=["x"]), {"b1": "x"})
    assert not result.passed
    assert result.failures == ("b9: block not translated",)


def test_every_block_probe_reports_each_failing_block() -> None:
    p = probe("*", must_not_match=["^«"])
    result = evaluate_probe(p, {"a": "«um", "b": "dois", "c": "«três"})
    assert not result.passed
    assert [f.split(":")[0] for f in result.failures] == ["a", "c"]
    assert evaluate_probe(p, {"b": "dois"}).passed
    assert evaluate_probe(p, {}).passed


def test_patterns_are_searched_per_line_and_ignore_placeholders() -> None:
    p = probe(must_not_match=["^—"], must_match=["Deus"])
    assert evaluate_probe(p, {"b1": "⟦1⟧Deus⟦/1⟧"}).passed
    assert not evaluate_probe(p, {"b1": "ok Deus\n— não"}).passed  # MULTILINE


def test_evaluate_probes_keeps_order_and_note() -> None:
    probes = [
        Probe(id="a", block_id="*", must_not_match=("x",), note="why"),
        Probe(id="b", block_id="*", must_match=("y",)),
    ]
    results = evaluate_probes(probes, {"1": "x"})
    assert [r.probe_id for r in results] == ["a", "b"]
    assert [r.passed for r in results] == [False, False]
    assert results[0].note == "why"


def test_a_probe_needs_a_valid_pattern() -> None:
    with pytest.raises(ValueError, match="no pattern"):
        Probe(id="p", block_id="*")
    with pytest.raises(ValueError, match="bad regex"):
        Probe(id="p", block_id="*", must_match=("(",))
    with pytest.raises(ValueError, match="extra"):
        Probe.model_validate({"id": "p", "block_id": "*", "must_match": ["a"], "oops": 1})


def test_parse_probes() -> None:
    assert parse_probes(None) == []
    probes = parse_probes([{"id": "a", "block_id": "*", "must_match": ["x"]}])
    assert probes[0].id == "a"
    with pytest.raises(ProbeFileError, match="list"):
        parse_probes({"id": "a"})
    with pytest.raises(ProbeFileError, match="duplicate"):
        parse_probes([{"id": "a", "block_id": "*", "must_match": ["x"]}] * 2)
    with pytest.raises(ProbeFileError, match="no pattern"):
        parse_probes([{"id": "a", "block_id": "*"}])


def test_load_probes_and_manifest_errors(tmp_path: Path) -> None:
    good = tmp_path / "a.yaml"
    good.write_text("- id: a\n  block_id: '*'\n  must_match: ['x']\n", encoding="utf-8")
    assert load_probes(good)[0].id == "a"
    bad = tmp_path / "bad.yaml"
    bad.write_text("- id: a\n  note: has: a colon\n", encoding="utf-8")
    with pytest.raises(ProbeFileError):
        load_probes(bad)
    with pytest.raises(ProbeFileError):
        load_manifest(bad)
    manifest = tmp_path / "m.yaml"
    manifest.write_text("samples:\n  x: {target: pt-BR, slug: s}\n", encoding="utf-8")
    loaded = load_manifest(manifest)
    assert loaded.samples["x"].slug == "s"
    manifest.write_text("samples:\n  x: {}\n", encoding="utf-8")
    with pytest.raises(ProbeFileError):
        load_manifest(manifest)


# ---------------------------------------------------------------- checked-in files


def test_the_checked_in_manifest_and_probe_files_load() -> None:
    manifest = load_manifest(SAMPLES / "manifest.yaml")
    assert {name: spec.target for name, spec in manifest.samples.items()} == {
        "pinocchio_en": "pt-BR",
        "verwandlung_de": "en-US",
        "horla_fr": "pt-BR",
        "quijote_es": "pt-BR",
        "miserables_fr": "es",
        "ivan_ilich_ru": "pt-BR",
    }
    files = {path.stem for path in (SAMPLES / "probes").glob("*.yaml")}
    assert files == set(manifest.samples)
    for name in manifest.samples:
        probes = load_probes(SAMPLES / "probes" / f"{name}.yaml")
        assert probes, name
        for item in probes:
            for pattern in (*item.must_match, *item.must_not_match):
                re.compile(pattern, re.MULTILINE)
            assert item.note, f"{name}/{item.id} has no note"
            assert item.block_id == "*" or re.fullmatch(r"\d{4}-\d{5}", item.block_id)
