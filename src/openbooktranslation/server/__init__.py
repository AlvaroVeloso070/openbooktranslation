"""The local web server: FastAPI app (``app.py``), routers, SSE and ``obt serve``."""

from openbooktranslation.server.app import create_app
from openbooktranslation.server.state import ServerOptions

__all__ = ["ServerOptions", "create_app"]
