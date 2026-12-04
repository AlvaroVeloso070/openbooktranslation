"""Every relative link in the Markdown docs resolves: the file exists, and so does the anchor.

Covers README.md, CONTRIBUTING.md, CHANGELOG.md, CLAUDE.md and docs/**. External links
(http, https, mailto) are not fetched: the test suite stays offline.
"""

from __future__ import annotations

import re
import unicodedata
from pathlib import Path
from urllib.parse import unquote

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
DOCS = sorted(
    [
        *(
            REPO_ROOT / name
            for name in ("README.md", "CONTRIBUTING.md", "CHANGELOG.md", "CLAUDE.md")
        ),
        *(REPO_ROOT / "docs").rglob("*.md"),
    ]
)

FENCE = re.compile(r"^\s*(```|~~~)")
INLINE_CODE = re.compile(r"`[^`]*`")
# [text](target) and ![alt](target); the target may carry a "title".
INLINE_LINK = re.compile(r"!?\[(?:[^\[\]]|\[[^\]]*\])*\]\(\s*<?([^)\s>]+)>?(?:\s+\"[^\"]*\")?\s*\)")
# [label]: target
REFERENCE_LINK = re.compile(r"^\s*\[[^\]]+\]:\s*<?(\S+?)>?(?:\s+.*)?$")
HEADING = re.compile(r"^(#{1,6})\s+(.+?)\s*#*\s*$")
EXTERNAL = re.compile(r"^[a-z][a-z0-9+.-]*:", re.IGNORECASE)


def _prose_lines(text: str) -> list[str]:
    """The lines outside fenced code blocks, with inline code removed."""
    lines: list[str] = []
    in_fence = False
    for line in text.splitlines():
        if FENCE.match(line):
            in_fence = not in_fence
            continue
        if not in_fence:
            lines.append(line)
    return lines


def links(text: str) -> list[str]:
    found: list[str] = []
    for line in _prose_lines(text):
        reference = REFERENCE_LINK.match(line)
        if reference is not None:
            found.append(reference.group(1))
            continue
        found.extend(INLINE_LINK.findall(INLINE_CODE.sub("", line)))
    return found


def slugify(heading: str) -> str:
    """GitHub's anchor for a heading."""
    text = re.sub(r"!?\[([^\]]*)\]\([^)]*\)", r"\1", heading)  # links keep their text
    text = text.replace("`", "").strip().lower()
    kept = "".join(
        ch for ch in text if ch in " -_" or unicodedata.category(ch)[0] in ("L", "N", "M")
    )
    return kept.replace(" ", "-")


def anchors(text: str) -> set[str]:
    seen: dict[str, int] = {}
    result: set[str] = set()
    for line in _prose_lines(text):
        match = HEADING.match(line)
        if match is None:
            continue
        slug = slugify(match.group(2))
        count = seen.get(slug, 0)
        seen[slug] = count + 1
        result.add(slug if count == 0 else f"{slug}-{count}")
    return result


def broken_links(doc: Path) -> list[str]:
    problems: list[str] = []
    for target in links(doc.read_text(encoding="utf-8")):
        if EXTERNAL.match(target):
            continue
        path_part, _, fragment = target.partition("#")
        resolved = (doc.parent / unquote(path_part)).resolve() if path_part else doc
        if not resolved.exists():
            problems.append(f"{target}: {resolved.relative_to(REPO_ROOT, walk_up=True)} not found")
            continue
        if (
            fragment
            and resolved.suffix == ".md"
            and fragment.lower() not in anchors(resolved.read_text(encoding="utf-8"))
        ):
            problems.append(f"{target}: no heading with anchor #{fragment}")
    return problems


@pytest.mark.parametrize("doc", DOCS, ids=lambda p: str(p.relative_to(REPO_ROOT)))
def test_relative_links_resolve(doc: Path) -> None:
    assert broken_links(doc) == []


def test_the_link_finder_sees_every_kind_of_link() -> None:
    text = "\n".join(
        [
            'See [the guide](docs/user-guide.md#install) and ![shot](img/a.png "Title").',
            "Not `[code](nope.md)`, and an [external](https://example.org) link.",
            "```",
            "[in a fence](nope.md)",
            "```",
            "[ref]: CONTRIBUTING.md#releasing",
        ]
    )

    assert links(text) == [
        "docs/user-guide.md#install",
        "img/a.png",
        "https://example.org",
        "CONTRIBUTING.md#releasing",
    ]


@pytest.mark.parametrize(
    ("heading", "slug"),
    [
        ("Definition of Done", "definition-of-done"),
        ("1. Overview", "1-overview"),
        ("`claude-subscription` (MVP)", "claude-subscription-mvp"),
        ("E10-1 Build includes the UI", "e10-1-build-includes-the-ui"),
        ("Links: [ADR 0002](adr/0002.md) and more", "links-adr-0002-and-more"),
        ("Pipeline config (`pipeline.yaml`)", "pipeline-config-pipelineyaml"),
    ],
)
def test_slugify_matches_github(heading: str, slug: str) -> None:
    assert slugify(heading) == slug


def test_duplicate_headings_get_numbered_anchors() -> None:
    assert anchors("# Notes\n## Notes\n### Other") == {"notes", "notes-1", "other"}


def test_a_broken_link_is_reported(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(f"{__name__}.REPO_ROOT", tmp_path)
    (tmp_path / "other.md").write_text("# Title\n", encoding="utf-8")
    doc = tmp_path / "doc.md"
    doc.write_text(
        "[ok](other.md#title) [missing](gone.md) [bad anchor](other.md#nope) [self](#x)\n# X\n",
        encoding="utf-8",
    )

    assert broken_links(doc) == [
        "gone.md: gone.md not found",
        "other.md#nope: no heading with anchor #nope",
    ]
