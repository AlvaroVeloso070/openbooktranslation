"""LLM engines: one protocol, pluggable backends (architecture §5, ADR 0002).

Import vendor engines from their modules (``engines.claude_subscription``,
``engines.anthropic_api``, ``engines.codex_cli``, ``engines.gemini_cli``, ``engines.ollama``)
or build them by id with :func:`create_engine`; this package itself does not import any
vendor SDK.
"""

from openbooktranslation.engines.base import (
    BlockIn,
    Effort,
    Engine,
    EngineCapabilities,
    EngineHealth,
    HealthStatus,
    TranslationRequest,
    TranslationResult,
    Usage,
)
from openbooktranslation.engines.errors import (
    AuthRequired,
    ContentRefused,
    EngineError,
    EngineUnavailable,
    InvalidOutput,
    InvalidOutputReason,
    RateLimited,
)
from openbooktranslation.engines.registry import (
    EngineInfo,
    UnknownEngineError,
    create_engine,
    get_engine_info,
    list_engines,
)

__all__ = [
    "AuthRequired",
    "BlockIn",
    "ContentRefused",
    "Effort",
    "Engine",
    "EngineCapabilities",
    "EngineError",
    "EngineHealth",
    "EngineInfo",
    "EngineUnavailable",
    "HealthStatus",
    "InvalidOutput",
    "InvalidOutputReason",
    "RateLimited",
    "TranslationRequest",
    "TranslationResult",
    "UnknownEngineError",
    "Usage",
    "create_engine",
    "get_engine_info",
    "list_engines",
]
