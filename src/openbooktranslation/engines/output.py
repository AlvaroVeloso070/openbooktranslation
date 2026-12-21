"""Shared parsing and validation of engine output.

Every engine funnels the model's answer through :func:`parse_translation_output` (raw text)
or :func:`validate_translation_payload` (already-decoded JSON), so all engines reject the
same things with the same :class:`~openbooktranslation.engines.errors.InvalidOutput` reasons.

Placeholder checks delegate to :func:`openbooktranslation.placeholders.validate` (E01). The
engine only sees block texts, so the expected placeholders are read from the source text, and
placeholders the source does not have are dropped first (:func:`drop_unknown_placeholders`),
as is JSON syntax a model left at the end of a text (:func:`strip_json_debris`).
When only some blocks break their placeholders, the :class:`InvalidOutput` carries the valid
ones (``valid``). The pipeline re-checks each translation against the block's stored spans
before saving it (:func:`check_spans`), mapping
:class:`~openbooktranslation.placeholders.PlaceholderError` to ``InvalidOutput``.
"""

from __future__ import annotations

import json
import re
from collections import Counter
from collections.abc import Sequence
from typing import Any, cast

from pydantic import BaseModel, ValidationError

from openbooktranslation import placeholders
from openbooktranslation.engines.base import TranslationRequest
from openbooktranslation.engines.errors import InvalidOutput, InvalidOutputReason
from openbooktranslation.model import InlineSpan

_FENCE_RE = re.compile(r"```[ \t]*(?:json|JSON)?[ \t]*\r?\n(.*?)\r?\n?[ \t]*```", re.DOTALL)
_MAX_IDS_IN_MESSAGE = 10
_MAX_BLOCKS_IN_MESSAGE = 3


# ---------------------------------------------------------------------------- placeholders


def spans_from_text(source: str) -> list[InlineSpan]:
    """The placeholders used in an encoded text, as minimal :class:`InlineSpan`s.

    Only ``n`` and ``void`` matter to :func:`placeholders.validate`. Stray brackets in the
    source are ignored (the source is ours; escaped brackets are not placeholders).
    """
    tokens, _ = placeholders.tokenize(source)
    spans: dict[int, InlineSpan] = {}
    for token in tokens:
        if token.kind != "text" and token.n not in spans:
            spans[token.n] = InlineSpan.model_construct(
                n=token.n, tag="span", attrs={}, void=token.kind == "void", nsmap={}, raw=None
            )
    return list(spans.values())


def check_placeholders(source: str, translation: str) -> str | None:
    """Check that ``translation`` keeps the placeholders of ``source``.

    Same placeholders (each exactly once), proper nesting, no unknown numbers, no stray
    brackets. Returns ``None`` when valid, otherwise a human-readable reason.
    """
    problems = placeholders.validate(translation, spans_from_text(source))
    if not problems:
        return None
    return "; ".join(problem.message for problem in problems)


def drop_unknown_placeholders(source: str, translation: str) -> str:
    """``translation`` without the placeholders that ``source`` does not have.

    Models sometimes add placeholders of their own (copied from the context, or invented);
    removing them loses nothing of the original. Missing, repeated and mis-nested placeholders
    are left for :func:`check_placeholders` to reject. A text with stray brackets is returned
    unchanged.
    """
    tokens, problems = placeholders.tokenize(translation)
    if problems:
        return translation
    expected = {
        (token.n, token.kind) for token in placeholders.tokenize(source)[0] if token.kind != "text"
    }
    kept = [token for token in tokens if token.kind == "text" or (token.n, token.kind) in expected]
    if len(kept) == len(tokens):
        return translation
    return placeholders.render(kept)


_DEBRIS_RE = re.compile(r'(")?\s*\}\s*(?:,\s*\{|\]\s*\})\s*"?\s*$')
"""JSON syntax left at the end of a text: ``…"}, {`` (the model began the next item inside
this one) or ``…"}]}`` (it closed the whole answer inside it)."""


def strip_json_debris(source: str, translation: str) -> str:
    """``translation`` without the JSON syntax a model left at its end (``"}, {``), unless
    the source ends that way too. The ``"`` before the brace stays when it closes a quotation
    of the text (the rest of the text has an odd number of ``"``); otherwise it was the JSON
    string's own closing quote."""
    match = _DEBRIS_RE.search(translation)
    if match is None or _DEBRIS_RE.search(source):
        return translation
    text = translation[: match.start()].rstrip()
    if match.group(1) and text.count('"') % 2 == 1:
        text += '"'
    return text


def check_spans(block_id: str, translation: str, spans: Sequence[InlineSpan]) -> None:
    """Check ``translation`` against a block's stored spans; raises :class:`InvalidOutput`
    (``placeholders``) when :func:`placeholders.parse` rejects it."""
    try:
        placeholders.parse(translation, spans)
    except placeholders.PlaceholderError as exc:
        raise InvalidOutput(InvalidOutputReason.PLACEHOLDERS, f"block {block_id}: {exc}") from exc


# ---------------------------------------------------------------------------- JSON decoding


def _ids(ids: list[str] | set[str]) -> str:
    ordered = sorted(ids)
    shown = ", ".join(ordered[:_MAX_IDS_IN_MESSAGE])
    if len(ordered) > _MAX_IDS_IN_MESSAGE:
        shown += f", … ({len(ordered)} total)"
    return shown


def decode_json_output(raw: str) -> Any:
    """Decode a JSON answer, tolerating a surrounding fenced code block.

    Raises :class:`InvalidOutput` (``not_json``) when no JSON can be decoded.
    """
    text = raw.strip()
    if not text:
        raise InvalidOutput(InvalidOutputReason.NOT_JSON, "empty output")
    try:
        return json.loads(text)
    except json.JSONDecodeError as exc:
        fence = _FENCE_RE.search(text)
        if fence is None:
            raise InvalidOutput(
                InvalidOutputReason.NOT_JSON, f"output is not JSON ({exc.msg})"
            ) from exc
        try:
            return json.loads(fence.group(1))
        except json.JSONDecodeError as inner:
            raise InvalidOutput(
                InvalidOutputReason.NOT_JSON, f"fenced block is not JSON ({inner.msg})"
            ) from inner


def validate_translation_payload(data: Any, request: TranslationRequest) -> dict[str, str]:
    """Validate a decoded ``{"translations": [{"id", "text"}, ...]}`` payload.

    Returns block id → text. Raises :class:`InvalidOutput` with a precise reason when the
    shape is wrong, ids differ from the request (duplicate, missing, extra) or a translation
    breaks placeholders (then ``valid`` holds the blocks that kept theirs). Placeholders the
    source does not have are removed, not rejected, and so is JSON syntax left at the end of
    a text (:func:`strip_json_debris`).
    """
    if not isinstance(data, dict) or "translations" not in data:
        raise InvalidOutput(
            InvalidOutputReason.BAD_SHAPE, 'expected an object with a "translations" array'
        )
    items = cast(dict[str, Any], data)["translations"]
    if not isinstance(items, list):
        raise InvalidOutput(InvalidOutputReason.BAD_SHAPE, '"translations" must be an array')

    pairs: list[tuple[str, str]] = []
    for index, item in enumerate(cast(list[Any], items)):
        if not isinstance(item, dict):
            raise InvalidOutput(
                InvalidOutputReason.BAD_SHAPE, f"translations[{index}] is not an object"
            )
        entry = cast(dict[str, Any], item)
        block_id, text = entry.get("id"), entry.get("text")
        if not isinstance(block_id, str) or not isinstance(text, str):
            raise InvalidOutput(
                InvalidOutputReason.BAD_SHAPE,
                f'translations[{index}] needs string "id" and "text" fields',
            )
        pairs.append((block_id, text))

    counts = Counter(block_id for block_id, _ in pairs)
    duplicates = {block_id for block_id, count in counts.items() if count > 1}
    if duplicates:
        raise InvalidOutput(InvalidOutputReason.DUPLICATE_IDS, f"duplicate ids: {_ids(duplicates)}")

    expected = set(request.block_ids)
    got = set(counts)
    if got - expected:
        raise InvalidOutput(
            InvalidOutputReason.EXTRA_IDS, f"unexpected ids: {_ids(got - expected)}"
        )
    if expected - got:
        raise InvalidOutput(InvalidOutputReason.MISSING_IDS, f"missing ids: {_ids(expected - got)}")

    translations = dict(pairs)
    valid: dict[str, str] = {}  # in request order
    problems: list[str] = []
    for block in request.blocks:
        text = strip_json_debris(block.text, translations[block.id])
        text = drop_unknown_placeholders(block.text, text)
        problem = check_placeholders(block.text, text)
        if problem is None:
            valid[block.id] = text
        else:
            problems.append(f"block {block.id}: {problem}")
    if problems:
        shown = problems[:_MAX_BLOCKS_IN_MESSAGE]
        if len(problems) > _MAX_BLOCKS_IN_MESSAGE:
            shown.append(f"… ({len(problems)} blocks)")
        raise InvalidOutput(InvalidOutputReason.PLACEHOLDERS, " | ".join(shown), valid=valid)
    return valid


def parse_translation_output(raw: str, request: TranslationRequest) -> dict[str, str]:
    """Parse and validate a raw translate answer (see :func:`validate_translation_payload`)."""
    return validate_translation_payload(decode_json_output(raw), request)


def parse_json_output[M: BaseModel](raw: str, schema: type[M]) -> M:
    """Parse a raw JSON answer (fences tolerated) into ``schema``."""
    data = decode_json_output(raw)
    return validate_json_payload(data, schema)


def validate_json_payload[M: BaseModel](data: Any, schema: type[M]) -> M:
    """Validate decoded JSON against ``schema``; raises :class:`InvalidOutput` (``schema``)."""
    try:
        return schema.model_validate(data)
    except ValidationError as exc:
        first = exc.errors()[0]
        location = ".".join(str(part) for part in first["loc"]) or "<root>"
        raise InvalidOutput(
            InvalidOutputReason.SCHEMA,
            f"does not match {schema.__name__}: {location}: {first['msg']}",
        ) from exc
