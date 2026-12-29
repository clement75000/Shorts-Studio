"""Small helpers to describe the format of Claude's answers."""

from collections.abc import Iterable
from typing import Any

TEXT = {"type": "string"}


def fields(properties: dict[str, Any]) -> dict[str, Any]:
    """An object that has all of these properties, and no other."""
    return {
        "type": "object",
        "properties": properties,
        "required": list(properties),
        "additionalProperties": False,
    }


def list_of(item: dict[str, Any]) -> dict[str, Any]:
    return {"type": "array", "items": item}


def one_of(names: Iterable[str]) -> dict[str, Any]:
    return {"type": "string", "enum": list(names)}
