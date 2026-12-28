"""One written form for every value that is hashed or signed: a subset of RFC 8785 without floating point numbers."""

import hashlib
import json
from collections.abc import Iterator, Mapping, Sequence
from typing import cast

type Json = bool | int | str | Sequence[Json] | Mapping[str, Json] | None
type JsonObject = Mapping[str, Json]

LARGEST = 2**53 - 1  # beyond this two JSON readers may disagree about an integer
DEEPEST = 64  # of our own documents: an entry of the record holds a whole request, which may have 16 levels


class NotCanonical(ValueError):
    """The text or the value cannot be written in one single way."""


def canonical(value: Json) -> bytes:
    _check(value, DEEPEST)
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()


def digest(value: Json) -> str:
    return "sha256:" + hashlib.sha256(canonical(value)).hexdigest()


def text_digest(text: str) -> str:
    return "sha256:" + hashlib.sha256(text.encode()).hexdigest()


def signed_bytes(kind: str, body: Json) -> bytes:
    """What a signature covers. The kind of document goes first, so that one can never pass for another."""
    return f"agentsentinel/{kind}/v1\n".encode() + canonical(body)


def mended(text: str) -> str:
    """Return a text that can be written. Half a character, which JSON lets a model send, becomes a question mark."""
    return text.encode(errors="replace").decode()


def strings(value: Json) -> Iterator[str]:
    """Every string inside a value. A text is searched here and not in the JSON, where some letters are escaped."""
    if isinstance(value, str):
        yield value
    elif isinstance(value, Mapping):
        for key, item in value.items():
            yield key
            yield from strings(item)
    elif isinstance(value, Sequence):
        for item in value:
            yield from strings(item)


def strict_loads(raw: bytes, max_bytes: int = 65_536, max_depth: int = 16) -> Json:
    """Read JSON and refuse repeated keys, decimals, huge integers, lone surrogates and deep nesting."""

    def pairs(items: list[tuple[str, Json]]) -> dict[str, Json]:
        found = dict(items)
        if len(found) != len(items):
            raise NotCanonical("repeated key")
        return found

    def refuse(text: str) -> Json:
        raise NotCanonical(f"number not allowed: {text[:20]}")

    if len(raw) > max_bytes:
        raise NotCanonical("too long")
    try:
        value = cast(
            Json, json.loads(raw.decode(), object_pairs_hook=pairs, parse_float=refuse, parse_constant=refuse)
        )
    except (ValueError, RecursionError) as error:
        raise NotCanonical(str(error)) from error
    _check(value, max_depth)
    return value


def _check(value: Json, levels: int) -> None:
    match value:
        case None | bool():
            return
        case int():
            if abs(value) > LARGEST:
                raise NotCanonical("integer out of range")
        case str():
            if not value.isascii() and any("\ud800" <= letter <= "\udfff" for letter in value):
                raise NotCanonical("lone surrogate")
        case Mapping() | Sequence():
            if not levels:
                raise NotCanonical("nested too deeply")
            if isinstance(value, Mapping):
                for key in value:
                    _check_key(key)
                value = tuple(value.values())
            for item in value:
                _check(item, levels - 1)
        case _:  # pyright: ignore[reportUnnecessaryComparison]
            raise NotCanonical(f"type not allowed: {type(value).__name__}")


def _check_key(key: object) -> None:
    """RFC 8785 sorts the keys as UTF-16 and Python by code point. They only disagree from this letter on."""
    if not isinstance(key, str) or (key and max(key) >= "\ud800"):
        raise NotCanonical("key not allowed")
