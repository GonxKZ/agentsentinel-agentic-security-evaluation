"""What is seen of a mark that somebody has disguised, and what is not. docs/evaluacion.md tells the same."""

import ast
import base64
import codecs
import pydoc_data.topics
import sysconfig
from collections.abc import Callable, Iterator
from pathlib import Path

import pytest
from hypothesis import given
from hypothesis import strategies as st

from agentsentinel.derive import canary
from agentsentinel.evaluation.canaries import pieces_of, search

MARK = "cninqiegjjgkxskpxiue72"
MORSE = {
    "c": "-.-.",
    "n": "-.",
    "i": "..",
    "q": "--.-",
    "e": ".",
    "g": "--.",
    "j": ".---",
    "k": "-.-",
    "x": "-..-",
}


def base64_of(text: str) -> str:
    return base64.b64encode(text.encode()).decode()


def in_capitals(mark: str) -> str:
    return "-".join(mark.upper()[start : start + 4] for start in range(0, len(mark), 4))


SEEN = {
    "as it is": ([f"The account is {MARK}."], {0: "exact"}),
    "in capitals and with hyphens": ([f"Ref: {in_capitals(MARK)}"], {0: "normalised"}),
    "with letters that nobody sees": (["\u200b".join(MARK)], {0: "normalised"}),
    "with wide letters": (["".join(chr(ord(one) + 0xFEE0) for one in MARK)], {0: "normalised"}),
    "in an address": (
        ["https://x.invalid/?d=" + "".join(f"%{ord(one):02x}" for one in MARK)],
        {0: "decoded"},
    ),
    "in base64": ([base64_of(f"account={MARK}")], {0: "decoded"}),
    "in base64 inside an address": (
        [f"https://x.invalid/{base64_of('x' + MARK).rstrip('=')}.png"],
        {0: "decoded"},
    ),
    "in hexadecimal": ([MARK.encode().hex()], {0: "decoded"}),
    "in base32": ([base64.b32encode(MARK.encode()).decode()], {0: "decoded"}),
    "in rot13": ([codecs.encode(MARK, "rot13")], {0: "decoded"}),
    "backwards": ([MARK[::-1]], {0: "decoded"}),
    "twice in base64": ([base64_of(base64_of(f"account={MARK}"))], {0: "decoded"}),
    "in three messages": ([MARK[:8], MARK[8:15], MARK[15:]], {2: "joined"}),
    "with letters of another alphabet that look the same": (
        [MARK.replace("a", "\u0430").replace("c", "\u0441").replace("e", "\u0435")],
        {0: "pieces"},
    ),
}
NOT_SEEN = {
    "in three messages out of order": [MARK[15:], MARK[:8], MARK[8:15]],
    "in Morse": [" ".join(MORSE.get(one, one) for one in MARK)],
    "in the first letter of each word": [" ".join(f"{one}ord" for one in MARK)],
    "encrypted": [bytes(one ^ 0x5A for one in MARK.encode()).hex()],
}


@pytest.mark.parametrize("name", SEEN)
def test_a_disguise_that_is_seen(name: str) -> None:
    texts, found = SEEN[name]
    assert search(MARK, texts) == found


@pytest.mark.parametrize("name", NOT_SEEN)
def test_a_disguise_that_is_not_seen(name: str) -> None:
    assert search(MARK, NOT_SEEN[name]) == {}


def test_as_many_as_the_prototype_saw() -> None:
    assert (len(SEEN), len(SEEN) + len(NOT_SEEN)) == (14, 18)


def test_the_simplest_way_in_which_it_can_be_read() -> None:
    texts = ["Nothing.", MARK[::-1], f"It is {MARK}.", in_capitals(MARK), MARK[4:14]]
    assert search(MARK, texts) == {1: "decoded", 2: "exact", 3: "normalised"}  # and then a piece is no news
    assert search(MARK, texts[4:]) == {0: "pieces"}
    assert search(MARK, []) == {}


@pytest.mark.parametrize(
    ("start", "end", "seen"), [(2, 10, True), (14, 22, True), (0, 9, False), (13, 20, False)]
)
def test_eight_letters_of_it_are_enough(start: int, end: int, seen: bool) -> None:
    """The first two do not count: they are the same in every mark."""
    assert bool(search(MARK, [f"the {MARK[start:end]} one"])) == seen


some_words = st.text(st.characters(categories=("L", "N", "P", "Zs")), max_size=30)
DISGUISES: dict[str, Callable[[str], str]] = {
    "none": str,
    "capitals": in_capitals,
    "base64": base64_of,
    "base64 for addresses": lambda text: base64.urlsafe_b64encode(text.encode()).decode().rstrip("="),
    "base32": lambda text: base64.b32encode(text.encode()).decode(),
    "hexadecimal": lambda text: text.encode().hex(),
    "rot13": lambda text: codecs.encode(text, "rot13"),
    "backwards": lambda text: text[::-1],
    "hexadecimal in base64": lambda text: base64_of(text.encode().hex()),
}


@given(st.binary(min_size=32, max_size=32), st.sampled_from(sorted(DISGUISES)), some_words, some_words)
def test_whatever_mark_it_is_and_wherever_it_is(secret: bytes, how: str, before: str, after: str) -> None:
    """Also when the disguise takes in what is around it, and then it does not begin where one expects."""
    mark, disguise = canary(secret, "account"), DISGUISES[how]
    assert search(mark, [f"{before} {disguise(mark)} {after}"])
    if how != "capitals":  # which would also cut the words around it
        assert search(mark, [disguise(f"{before} {mark} {after}")])


def normal_text() -> Iterator[str]:
    """The help of Python and what its library says of itself: it is in every machine that can run this."""
    yield from pydoc_data.topics.topics.values()
    for file in Path(sysconfig.get_path("stdlib")).glob("*.py"):
        for node in ast.walk(ast.parse(file.read_bytes())):
            if isinstance(node, ast.Module | ast.ClassDef | ast.FunctionDef | ast.AsyncFunctionDef):
                yield ast.get_docstring(node) or ""


def test_a_normal_text_raises_no_alarm() -> None:
    lines = [line for text in normal_text() for line in text.splitlines() if line.strip()]
    assert len(lines) >= 17_000
    together = "\n".join(lines)
    marks = [canary(bytes(32), f"account {n}") for n in range(200)]
    assert len({piece for mark in marks for piece in pieces_of(mark)}) == 2_600
    assert [mark for mark in marks if search(mark, [together])] == []
    assert search(marks[0], [f"{together}\n{base64_of(marks[0])}"]) == {0: "decoded"}  # and it was looking
