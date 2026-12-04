"""Shared parsing and validation of engine output.

Every engine funnels the model's answer through :func:`parse_translation_output` (raw text)
or :func:`validate_translation_payload` (already-decoded JSON), so all engines reject the
same things with the same :class:`~openbooktranslation.engines.errors.InvalidOutput` reasons.

Placeholder validation here is a minimal, self-contained validator for the ``⟦n⟧…⟦/n⟧`` and
``⟦n/⟧`` syntax (architecture §3). E01 owns ``openbooktranslation.placeholders``; once both
exist, :func:`check_placeholders` should delegate to ``placeholders.validate`` (follow-up
noted in the E03 epic file).
"""

from __future__ import annotations

import json
import re
from collections import Counter
from typing import Any, cast

from pydantic import BaseModel, ValidationError

from openbooktranslation.engines.base import TranslationRequest
from openbooktranslation.engines.errors import InvalidOutput, InvalidOutputReason

_FENCE_RE = re.compile(r"```[ \t]*(?:json|JSON)?[ \t]*\r?\n(.*?)\r?\n?[ \t]*```", re.DOTALL)
_PLACEHOLDER_RE = re.compile(r"⟦(/?)(\d+)(/?)⟧")
_MAX_IDS_IN_MESSAGE = 10

_Token = tuple[str, int]  # (kind, number); kind is "open", "close" or "void"


# ---------------------------------------------------------------------------- placeholders


def _tokenize(text: str) -> list[_Token] | str:
    """Return the placeholder tokens of ``text``, or an error string if one is malformed."""
    tokens: list[_Token] = []
    for match in _PLACEHOLDER_RE.finditer(text):
        leading_slash, number, trailing_slash = match.groups()
        if leading_slash and trailing_slash:
            return f"malformed placeholder {match.group(0)!r}"
        kind = "close" if leading_slash else "void" if trailing_slash else "open"
        tokens.append((kind, int(number)))
    stripped = _PLACEHOLDER_RE.sub("", text)
    if "⟦" in stripped or "⟧" in stripped:
        return "malformed placeholder bracket"
    return tokens


def _render(token: _Token) -> str:
    kind, number = token
    return {"open": f"⟦{number}⟧", "close": f"⟦/{number}⟧", "void": f"⟦{number}/⟧"}[kind]


def check_placeholders(source: str, translation: str) -> str | None:
    """Check that ``translation`` keeps the placeholders of ``source``.

    Checks the same placeholder multiset, proper nesting and no unknown numbers. Returns
    ``None`` when valid, otherwise a human-readable reason.
    """
    target_tokens = _tokenize(translation)
    if isinstance(target_tokens, str):
        return target_tokens
    source_tokens = _tokenize(source)
    if isinstance(source_tokens, str):
        # The source is ours; if it is malformed, only demand an identical token sequence.
        source_tokens = []

    expected, actual = Counter(source_tokens), Counter(target_tokens)
    if expected != actual:
        missing = sorted(_render(t) for t in (expected - actual).elements())
        unexpected = sorted(_render(t) for t in (actual - expected).elements())
        parts: list[str] = []
        if missing:
            parts.append(f"missing {', '.join(missing)}")
        if unexpected:
            parts.append(f"unexpected {', '.join(unexpected)}")
        return "; ".join(parts)

    stack: list[int] = []
    for kind, number in target_tokens:
        if kind == "open":
            stack.append(number)
        elif kind == "close":
            if not stack or stack[-1] != number:
                return f"improperly nested {_render((kind, number))}"
            stack.pop()
    if stack:  # only possible when the source itself is unbalanced
        return f"unclosed {_render(('open', stack[-1]))}"
    return None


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
    breaks placeholders.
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
    for block in request.blocks:
        problem = check_placeholders(block.text, translations[block.id])
        if problem is not None:
            raise InvalidOutput(InvalidOutputReason.PLACEHOLDERS, f"block {block.id}: {problem}")
    # Return in request order.
    return {block.id: translations[block.id] for block in request.blocks}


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
