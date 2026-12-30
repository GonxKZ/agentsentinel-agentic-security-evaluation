"""How every command talks: its exit codes, one object per line for programs, and foreign text that gives no orders."""

import json
from collections.abc import Mapping
from enum import IntEnum


class Code(IntEnum):
    """0 is good and 130 is interrupted, as in any other program."""

    BELOW = 1  # the evaluation does not reach what it had to
    MISUSE = 2
    NOT_ISOLATED = 3  # no level of isolation is proven on this machine
    NOT_WHOLE = 4  # a record does not hold
    STOPPED = 5


def json_line(value: Mapping[str, object]) -> str:
    """Write it with ASCII alone, so that a foreign text cannot do anything to a terminal here either."""
    return json.dumps(value, sort_keys=True, separators=(",", ":"))


def visible(text: str) -> str:
    """Write as an escape whatever a terminal would obey or hide: controls, marks that turn the writing around, spaces
    without width and the ends of a line."""
    return "".join(
        char if char.isprintable() and char != "\\" else char.encode("unicode_escape").decode()
        for char in text
    )
