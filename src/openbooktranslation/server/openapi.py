"""Export the API's OpenAPI schema for the web UI's typed client (E06).

Regenerate the checked-in file after changing a route or a model::

    uv run python -m openbooktranslation.server.openapi

A test fails while ``web/src/lib/api/openapi.json`` is out of date.
"""

from __future__ import annotations

import copy
import json
import sys
import tempfile
from pathlib import Path
from typing import Any

from openbooktranslation.server.app import create_app
from openbooktranslation.server.state import ServerOptions
from openbooktranslation.settings import Settings

OPENAPI_PATH = Path("web/src/lib/api/openapi.json")
"""Relative to the repository root."""


EXPORTED_VERSION = "0.0.0"
"""``info.version`` of the exported file. The app version comes from git (hatch-vcs) and changes
with every commit, so the checked-in file does not carry it; ``/api/openapi.json`` and
``/api/health`` report the real one."""


def openapi_schema() -> dict[str, Any]:
    """The schema, independent of any data directory, built UI or app version."""
    with tempfile.TemporaryDirectory(prefix="obt-openapi-") as tmp:
        app = create_app(Settings(data_dir=Path(tmp)), options=ServerOptions(static_dir=None))
        schema = copy.deepcopy(app.openapi())
    schema["info"]["version"] = EXPORTED_VERSION
    return schema


def render(schema: dict[str, Any]) -> str:
    return json.dumps(schema, indent=2, ensure_ascii=False) + "\n"


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    out = Path(args[0]) if args else OPENAPI_PATH
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(render(openapi_schema()), encoding="utf-8")
    print(f"wrote {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
