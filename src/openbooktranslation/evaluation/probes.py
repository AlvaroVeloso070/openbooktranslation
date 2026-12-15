"""Deterministic probes: regex checks over the translated blocks of a sample.

A probe file is a YAML list (one file per sample)::

    - id: thought-not-dialogue
      block_id: "0006-00008"      # a block id, or "*" for every block
      must_not_match: ['^\\s*[-—]']
      note: the source quotes a thought, which stays between quotation marks

Patterns are searched (``re.search``, ``MULTILINE``) in the translation with placeholders
stripped. For a block id, the block must exist and every ``must_match`` pattern must be found
and no ``must_not_match`` pattern may be. For ``"*"``, ``must_not_match`` is checked on every
block and ``must_match`` on every block too (so use it sparingly). A probe passes when it has no
failure.
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from openbooktranslation.placeholders import strip_placeholders

ALL_BLOCKS = "*"
_FLAGS = re.MULTILINE


class ProbeFileError(ValueError):
    """A probe or manifest file is malformed."""


class Probe(BaseModel):
    """One deterministic check, on one block or on every block."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    id: str = Field(min_length=1)
    block_id: str = Field(min_length=1)
    must_match: tuple[str, ...] = ()
    must_not_match: tuple[str, ...] = ()
    note: str = ""

    @field_validator("must_match", "must_not_match")
    @classmethod
    def _compile(cls, patterns: tuple[str, ...]) -> tuple[str, ...]:
        for pattern in patterns:
            try:
                re.compile(pattern, _FLAGS)
            except re.error as error:
                raise ValueError(f"bad regex {pattern!r}: {error}") from error
        return patterns

    @model_validator(mode="after")
    def _has_a_pattern(self) -> Probe:
        if not self.must_match and not self.must_not_match:
            raise ValueError(f"probe {self.id!r} has no pattern")
        return self


class ProbeResult(BaseModel):
    """The outcome of one probe."""

    model_config = ConfigDict(frozen=True)

    probe_id: str
    passed: bool
    failures: tuple[str, ...] = ()
    """One line per failure: the block and what went wrong."""
    note: str = ""


def parse_probes(data: object, *, source: str = "probes") -> list[Probe]:
    """Probes from loaded YAML (a list of mappings); ids must be unique."""
    if data is None:
        return []
    if not isinstance(data, list):
        raise ProbeFileError(f"{source}: expected a list of probes")
    entries: list[Any] = data  # pyright: ignore[reportUnknownVariableType]
    probes: list[Probe] = []
    for entry in entries:
        try:
            probes.append(Probe.model_validate(entry))
        except ValueError as error:
            raise ProbeFileError(f"{source}: {error}") from error
    ids = [probe.id for probe in probes]
    duplicates = sorted({i for i in ids if ids.count(i) > 1})
    if duplicates:
        raise ProbeFileError(f"{source}: duplicate probe ids {duplicates}")
    return probes


def load_probes(path: Path) -> list[Probe]:
    """Probes from a YAML file."""
    try:
        data: object = yaml.safe_load(path.read_text(encoding="utf-8"))
    except yaml.YAMLError as error:
        raise ProbeFileError(f"{path}: {error}") from error
    return parse_probes(data, source=str(path))


def _check_block(probe: Probe, block_id: str, text: str) -> list[str]:
    failures: list[str] = []
    for pattern in probe.must_match:
        if not re.search(pattern, text, _FLAGS):
            failures.append(f"{block_id}: missing {pattern!r}")
    for pattern in probe.must_not_match:
        found = re.search(pattern, text, _FLAGS)
        if found:
            failures.append(f"{block_id}: found {pattern!r} ({found.group(0)!r})")
    return failures


def evaluate_probe(probe: Probe, translations: Mapping[str, str]) -> ProbeResult:
    """Run one probe over ``{block_id: translation}``."""
    failures: list[str] = []
    if probe.block_id == ALL_BLOCKS:
        for block_id, text in translations.items():
            failures += _check_block(probe, block_id, strip_placeholders(text))
    elif probe.block_id in translations:
        failures = _check_block(
            probe, probe.block_id, strip_placeholders(translations[probe.block_id])
        )
    else:
        failures = [f"{probe.block_id}: block not translated"]
    return ProbeResult(
        probe_id=probe.id, passed=not failures, failures=tuple(failures), note=probe.note
    )


def evaluate_probes(probes: Sequence[Probe], translations: Mapping[str, str]) -> list[ProbeResult]:
    """Run every probe, in order."""
    return [evaluate_probe(probe, translations) for probe in probes]


# ---------------------------------------------------------------- the sample manifest


class SampleSpec(BaseModel):
    """One sample of the evaluation set."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    target: str = Field(min_length=1)
    """Target language tag (``pt-BR``)."""
    slug: str | None = None
    """The slug the book gets as a project; lets ``probes``/``judge`` recognise projects made
    outside the harness (an older evaluation's data dir)."""


class Manifest(BaseModel):
    """``scripts/quality_samples/manifest.yaml``: sample name → spec."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    samples: dict[str, SampleSpec]


def load_manifest(path: Path) -> Manifest:
    try:
        data: object = yaml.safe_load(path.read_text(encoding="utf-8"))
        return Manifest.model_validate(data)
    except (yaml.YAMLError, ValueError) as error:
        raise ProbeFileError(f"{path}: {error}") from error
