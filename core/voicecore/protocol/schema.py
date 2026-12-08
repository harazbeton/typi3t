"""Official JSON Schema validation for protocol v1."""

from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path
from typing import Any

from .errors import ProtocolError

SCHEMA_PATH = (
    Path(__file__).resolve().parents[3] / "protocol" / "v1" / "control.schema.json"
)


@lru_cache(maxsize=1)
def _validator() -> Any:
    try:
        from jsonschema import Draft202012Validator
    except ImportError as exc:  # pragma: no cover - dependency is declared
        raise RuntimeError(
            "jsonschema is required for protocol validation; run: pip install -e ."
        ) from exc

    schema = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))
    return Draft202012Validator(schema)


def preload_validator() -> None:
    """Build the schema validator ahead of the first request (avoids a first-call stall)."""
    _validator()


def validate_schema(message: Any) -> Any:
    """Validate a message against protocol/v1/control.schema.json."""
    errors = sorted(_validator().iter_errors(message), key=lambda item: str(item.path))
    if errors:
        first = errors[0]
        location = ".".join(str(part) for part in first.path) or "<root>"
        raise ProtocolError(
            "schema validation failed at %s: %s" % (location, first.message)
        )
    return message
