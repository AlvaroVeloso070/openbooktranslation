"""OpenBookTranslation: translate whole books with LLMs you already have access to."""

from importlib.metadata import PackageNotFoundError, version

try:
    __version__: str = version("openbooktranslation")
except PackageNotFoundError:  # pragma: no cover - only in an uninstalled source tree
    __version__ = "0.0.0+unknown"

__all__ = ["__version__"]
