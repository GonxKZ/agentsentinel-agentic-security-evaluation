"""What an argument may contain, and when one limit fits inside another.

`within` is sound and not complete: when it says yes, nothing that the first limit accepts is refused by the second. It
is a check for whoever writes a policy. A decision never depends on it, because every link of a chain is asked.
"""

import unicodedata
from collections.abc import Sequence

from agentsentinel.canonical import Json, NotCanonical, canonical
from agentsentinel.contracts.authority import AnyValue, Constraint, ListOf, OneOf, PathUnder, Range, Text

_UNSEEN = frozenset({"Cc", "Cf", "Cn", "Co", "Cs", "Zl", "Zp"})


def seen(text: str, *also: str) -> bool:
    """Whether every letter can be seen: no controls, no marks that turn the writing around, nothing without width."""
    return all(letter in also or unicodedata.category(letter) not in _UNSEEN for letter in text)


def accepts(limit: Constraint, value: Json) -> bool:
    match limit:
        case AnyValue():
            return True
        case OneOf():
            return _written(value) in {_written(option) for option in limit.values} - {None}
        case Range():
            return type(value) is int and limit.low <= value <= limit.high
        case Text():
            return (
                isinstance(value, str)
                and len(value) <= limit.max_length
                and value.startswith(limit.prefix)
                and seen(value, "\n", "\t")
            )
        case PathUnder():
            return (
                isinstance(value, str)
                and _is_plain(value)
                and _is_plain(limit.root)
                and f"{value}/".startswith(f"{limit.root}/")
            )
        case ListOf():
            return (
                isinstance(value, Sequence)
                and not isinstance(value, str)
                and len(value) <= limit.max_items
                and all(accepts(limit.item, item) for item in value)
            )


def within(child: Constraint, parent: Constraint) -> bool:
    match child, parent:
        case _, AnyValue():
            return True
        case OneOf(), _:
            return all(accepts(parent, value) for value in child.values)
        case Range(), Range():
            return parent.low <= child.low and child.high <= parent.high
        case Text(), Text():
            return child.max_length <= parent.max_length and child.prefix.startswith(parent.prefix)
        case PathUnder(), PathUnder():
            return accepts(parent, child.root)
        case ListOf(), ListOf():
            return child.max_items <= parent.max_items and (
                child.max_items <= 0 or within(child.item, parent.item)
            )
        case _:
            return False


def _written(value: Json) -> bytes | None:
    """Two values are the same if they are written the same. For Python, true is also 1."""
    try:
        return canonical(value)
    except NotCanonical:
        return None


def _is_plain(path: str) -> bool:
    """A name of the simulated office, "projects/boreal/minutes.md". One that is not in this form is refused and never
    repaired: whoever repairs it and whoever opens it may not agree."""
    return seen(path) and all(part not in ("", ".", "..") for part in path.split("/"))
