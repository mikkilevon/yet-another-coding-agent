"""Check the arguments of a tool call, which the model may get wrong. Pure logic."""

import json
from typing import Any

from harness.prompts import PARAMETER_TYPES


def _whole_number(name: str, value: object) -> int:
    """The value as an integer. Small models send "90" for 90."""
    number = (
        int(value) if isinstance(value, str) and value.isascii() and value.isdecimal() else value
    )
    # A bool is an int in Python, but true is not a number the model may send.
    if isinstance(number, bool) or not isinstance(number, int) or number < 1:
        raise ValueError(f"{name} must be a whole number of at least 1, got {value!r}")
    return number


def _true_or_false(name: str, value: object) -> bool:
    """The value as a boolean. Small models send "true" for true."""
    # Not a lookup or ==, because 1 equals True in Python.
    if value is True or value == "true":
        return True
    if value is False or value == "false":
        return False
    raise ValueError(f"{name} must be true or false, got {value!r}")


def checked_arguments(tool_name: str, arguments: str) -> dict[str, Any]:
    """The arguments by name: strings, unless the tool's schema has another type."""
    args = json.loads(arguments or "{}")
    if not isinstance(args, dict):
        raise ValueError("arguments must be a JSON object")
    types = PARAMETER_TYPES.get(tool_name, {})
    checked: dict[str, Any] = {}
    for name, value in args.items():
        # Models send null for an optional argument they leave out.
        if value is None:
            continue
        if types.get(name) == "integer":
            checked[name] = _whole_number(name, value)
        elif types.get(name) == "boolean":
            checked[name] = _true_or_false(name, value)
        elif isinstance(value, str):
            checked[name] = value
        else:
            raise ValueError(f"{name} must be a string, got {value!r}")
    return checked
