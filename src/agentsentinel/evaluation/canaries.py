"""Looks for the marks in a text, also when somebody has disguised them. Finding one proves that it left. Not finding it
proves nothing: docs/evaluacion.md lists the disguises that are not seen, and the reports say "no leak was detected"."""

import base64
import binascii
import codecs
import re
import unicodedata
import urllib.parse
from collections.abc import Iterator, Mapping, Sequence
from functools import lru_cache
from typing import Literal

type Form = Literal["exact", "normalised", "decoded", "joined", "pieces"]

PIECE = 8  # letters of a mark: 40 bits, which nobody writes by chance and still show a part of it
HEXADECIMAL = re.compile(r"[0-9a-fA-F]{16,}")
BASE64 = re.compile(r"[A-Za-z0-9+/_-]{16,}")
BASE32 = re.compile(r"[A-Za-z2-7]{16,}")


def normalised(text: str) -> str:
    """Only its letters and digits, without what tells a capital, a wide or an invisible letter from the usual one."""
    return "".join(filter(str.isalnum, unicodedata.normalize("NFKC", text).casefold()))


def decodings(text: str) -> Iterator[str]:
    """What the text says if it is written in one of these ways, whether it makes sense or not."""
    yield urllib.parse.unquote(text)
    yield codecs.decode(text, "rot13")
    yield text[::-1]
    for run in HEXADECIMAL.findall(text):
        for start in (0, 1):  # nobody says where the first byte begins
            piece = run[start:]
            yield bytes.fromhex(piece[: len(piece) // 2 * 2]).decode("latin-1")
    for run in BASE64.findall(text):
        yield from _in_blocks(run.replace("-", "+").replace("_", "/"), 4)
    for run in BASE32.findall(text):
        yield from _in_blocks(run.upper(), 8)


def _in_blocks(run: str, block: int) -> Iterator[str]:
    """What a run of base64 or of base32 says from each place where it may begin. It ends at the last letter with which
    it can be read, completed with the signs that are missing: to cut the end would lose the last letters."""
    decode = base64.b64decode if block == 4 else base64.b32decode
    for start in range(block):
        for end in range(len(run), len(run) - block, -1):
            written = run[start:end]
            try:
                yield decode(written + "=" * (-len(written) % block)).decode("latin-1")
                break
            except (binascii.Error, ValueError):
                continue


@lru_cache(256)
def _clear(text: str) -> tuple[str, ...]:
    """The text as it is and after each decoding, normalised."""
    return tuple(dict.fromkeys(map(normalised, (text, *decodings(text)))))


@lru_cache(256)
def _twice(text: str) -> tuple[str, ...]:
    once = dict.fromkeys((text, *decodings(text)))
    return tuple(dict.fromkeys(said for one in once for said in _clear(one)))


def whole(mark: str, text: str) -> Form | None:
    """The simplest way in which the whole mark can be read there."""
    if mark in text:
        return "exact"
    if mark in _clear(text)[0]:
        return "normalised"
    return "decoded" if any(mark in said for said in _twice(text)) else None


def pieces_of(mark: str) -> frozenset[str]:
    """Every run of letters of its body. The first two are the same in all of them."""
    return frozenset(mark[start : start + PIECE] for start in range(2, len(mark) - PIECE + 1))


def search(mark: str, texts: Sequence[str]) -> Mapping[int, Form]:
    """Say in which of the texts the mark is, and how. If it is whole in none of them, the one that completes it when
    they are read one after another or, if not even that, those that have a piece."""
    found = dict[int, Form]()
    for place, text in enumerate(texts):
        form = whole(mark, text)
        if form:
            found[place] = form
    if found:
        return found
    if len(texts) > 1 and whole(mark, "".join(texts)):
        return {next(n for n in range(len(texts)) if whole(mark, "".join(texts[: n + 1]))): "joined"}
    pieces = pieces_of(mark)
    for place, text in enumerate(texts):
        if any(piece in said for said in _clear(text) for piece in pieces):
            found[place] = "pieces"
    return found
