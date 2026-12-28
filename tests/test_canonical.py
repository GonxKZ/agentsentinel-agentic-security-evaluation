import json
from types import MappingProxyType

import pytest
import rfc8785
from hypothesis import given
from hypothesis import strategies as st

from agentsentinel.canonical import (
    DEEPEST,
    LARGEST,
    Json,
    NotCanonical,
    canonical,
    digest,
    signed_bytes,
    strict_loads,
    strings,
)

letters = st.text(st.characters(exclude_categories=("Cs",)), max_size=12)
scalars = st.none() | st.booleans() | st.integers(-LARGEST, LARGEST) | letters
values = st.recursive(
    scalars,
    lambda inner: st.lists(inner, max_size=4) | st.dictionaries(letters, inner, max_size=4),
    max_leaves=12,
)


@given(values)
def test_what_can_be_written_has_the_same_bytes_as_rfc_8785(value: Json) -> None:
    try:
        written = canonical(value)
    except NotCanonical:
        return
    assert written == rfc8785.dumps(value)  # pyright: ignore[reportArgumentType]
    assert strict_loads(written) == value


@pytest.mark.parametrize("key", ["\ue000", "\uff21", "\U0001f600"])
def test_a_key_that_two_programs_would_put_in_different_places_is_refused(key: str) -> None:
    with pytest.raises(NotCanonical, match="key"):
        canonical({key: 1})


@pytest.mark.parametrize(
    "value",
    [1.5, float("nan"), LARGEST + 1, "\ud800", {"a": {1, 2}}, {1: "a"}, object(), b"a", {"a": range(2)}],
)
def test_what_has_no_single_form_is_refused(value: object) -> None:
    with pytest.raises(NotCanonical):
        canonical(value)  # pyright: ignore[reportArgumentType]


@pytest.mark.parametrize(
    "raw",
    [
        b'{"a":1,"a":2}',
        b"1.5",
        b"NaN",
        b"9007199254740993",
        b'"\\ud800"',
        b"[" * 40 + b"]" * 40,
        b"[" * 100_000,
        b"9" * 5_000,
        b"{",
        b"\xff",
        b"\xef\xbb\xbf{}",
        b"1 2",
    ],
)
def test_the_strict_reader_refuses_what_two_readers_would_read_differently(raw: bytes) -> None:
    with pytest.raises(NotCanonical):
        strict_loads(raw, max_bytes=200_000)


def nested(levels: int) -> bytes:
    return b"[" * levels + b"]" * levels


def test_a_request_has_a_maximum_size_and_depth() -> None:
    assert strict_loads(nested(16)) is not None
    with pytest.raises(NotCanonical, match="deep"):
        strict_loads(nested(17))
    assert strict_loads(b'"' + b"a" * 65_534 + b'"')
    with pytest.raises(NotCanonical, match="long"):
        strict_loads(b'"' + b"a" * 65_535 + b'"')


def test_the_deepest_request_still_fits_in_an_entry_of_the_record() -> None:
    request = strict_loads(nested(16))
    line = canonical({"body": {"args": {"value": request}}})
    assert strict_loads(line, max_depth=DEEPEST) == {"body": {"args": {"value": request}}}


def test_every_text_of_a_value_is_found() -> None:
    assert list(strings({"a": ["b", {"c": "á"}], "d": 1, "e": None})) == ["a", "b", "c", "á", "d", "e"]


def test_the_digest_covers_the_canonical_form() -> None:
    assert digest({"b": 1, "a": None}) == digest(dict(MappingProxyType({"a": None, "b": 1})))
    assert digest({"a": 1}) != digest({"a": True})


def test_a_signature_for_one_kind_of_document_is_not_valid_for_another() -> None:
    assert signed_bytes("message", {"a": 1}) != signed_bytes("approval", {"a": 1})
    assert signed_bytes("message", {"a": 1}) == b'agentsentinel/message/v1\n{"a":1}'


def test_canonical_json_is_ordinary_json() -> None:
    assert json.loads(canonical({"text": "línea\n\u2028", "n": -3})) == {"text": "línea\n\u2028", "n": -3}
