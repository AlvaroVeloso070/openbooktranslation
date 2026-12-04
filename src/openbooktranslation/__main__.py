"""Allow ``python -m openbooktranslation``."""

from openbooktranslation.cli import app

if __name__ == "__main__":  # pragma: no cover - thin entry point, exercised via the CLI tests
    app(prog_name="obt")
