"""Small helpers for consistent, agent-friendly CLI output."""

from __future__ import annotations

import json
import sys
from typing import Any


def emit(data: Any) -> None:
    """Print data as pretty JSON to stdout (the agent's primary interface)."""
    print(json.dumps(data, indent=2, ensure_ascii=False))


def emit_error(message: str) -> None:
    """Print an error to stderr and exit non-zero."""
    print(f"error: {message}", file=sys.stderr)
    sys.exit(1)


def as_dict(obj: Any) -> dict:
    """Normalize a googleapiclient resource (dict-like) to a plain dict."""
    if obj is None:
        return {}
    if isinstance(obj, dict):
        return {k: as_dict(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return {"items": [as_dict(v) for v in obj]}  # pragma: no cover
    return {"value": obj}
