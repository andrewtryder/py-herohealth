"""Helpers for reducing output; summaries are not anonymized."""

from __future__ import annotations

from typing import Any


def summarize(obj: Any, *, depth: int = 2) -> Any:
    """Summarize nesting; keys, numbers and booleans may still be sensitive."""
    if depth < 0:
        return type(obj).__name__
    if obj is None or isinstance(obj, (bool, int, float)):
        return obj
    if isinstance(obj, str):
        return f"str(len={len(obj)})"
    if isinstance(obj, list):
        if not obj:
            return []
        return [summarize(obj[0], depth=depth - 1), f"...(+{len(obj) - 1})"]
    if isinstance(obj, dict):
        return {str(k): summarize(v, depth=depth - 1) for k, v in obj.items()}
    return type(obj).__name__
