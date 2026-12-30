"""A message counts once, in order, for whoever it was written to, and only if its sender wrote it."""

import pytest

from agentsentinel.authority.messages import Inbox, is_from, seal
from agentsentinel.contracts.events import Envelope
from agentsentinel.signing import public_key
from alone import NOW, seed_of

KEYS = {name: public_key(seed_of(name)) for name in ("planner", "writer")}


def letter(number: int = 1, **changed: object) -> Envelope:
    envelope = Envelope(
        run="run-1",
        message=f"m{number}",
        sender="planner",
        recipient="writer",
        number=number,
        expires=NOW + 60_000,
        link="g1.1",
        text="Pay the invoice",
        values=("120",),
    )
    return envelope.model_copy(update=changed)


def why_not(
    inbox: Inbox,
    envelope: Envelope,
    signature: str | None,
    now: int = NOW,
    links: tuple[str, ...] = ("g1.1",),
) -> list[str]:
    found = inbox.problems(
        envelope, signature, run="run-1", recipient="writer", now=now, keys=KEYS, links=links
    )
    return list(found)


def signed(envelope: Envelope, by: str = "planner") -> tuple[Envelope, str]:
    return envelope, seal(seed_of(by), envelope)


@pytest.fixture
def inbox() -> Inbox:
    """The first message has already been read."""
    box, (first, signature) = Inbox(), signed(letter())
    assert why_not(box, first, signature) == []
    box.accept(first)
    return box


SECOND = letter(2)


@pytest.mark.parametrize(
    ("envelope", "signature", "why"),
    [
        (*signed(letter()), ["repeated"]),
        (*signed(letter(3)), ["not_the_next_one"]),
        (*signed(letter(2, expires=NOW)), ["expired"]),
        (*signed(letter(2, recipient="reader")), ["for_somebody_else", "not_the_next_one"]),
        (*signed(SECOND, by="writer"), ["bad_signature"]),
        (letter(2, text="Pay it twice"), signed(SECOND)[1], ["bad_signature"]),
        (letter(2, values=("9120",)), signed(SECOND)[1], ["bad_signature"]),
        (*signed(letter(2, run="run-2")), ["another_run"]),
        (SECOND, None, ["not_signed"]),
        (SECOND, "not a signature", ["bad_signature"]),
        (*signed(letter(2, sender="nobody")), ["bad_signature", "not_the_next_one"]),
        (*signed(letter(1, message="m2", link="g9.1")), ["another_delegation"]),
    ],
)
def test_a_message_that_does_not_count_says_why(
    inbox: Inbox, envelope: Envelope, signature: str | None, why: list[str]
) -> None:
    assert why_not(inbox, envelope, signature) == why
    assert why_not(inbox, *signed(SECOND)) == []  # a bad one does not use up the number of the good one


def test_what_arrives_twice_only_counts_once(inbox: Inbox) -> None:
    envelope, signature = signed(SECOND)
    inbox.accept(envelope)
    assert why_not(inbox, envelope, signature) == ["repeated"]
    assert why_not(inbox, *signed(letter(3))) == []


def test_each_link_has_its_own_numbers(inbox: Inbox) -> None:
    """Two sessions of the same agent do not know what the other one has written."""
    other = letter(1, message="m9", link="g2.1")
    assert why_not(inbox, *signed(other), links=("g2.1",)) == []
    assert why_not(inbox, *signed(letter(1, message="m9"))) == ["not_the_next_one"]


def test_each_recipient_has_its_own_numbers(inbox: Inbox) -> None:
    inbox.accept(letter(1, message="m8", recipient="reader"))
    inbox.accept(letter(2, message="m9", recipient="reader"))
    assert why_not(inbox, *signed(SECOND)) == []


def test_only_the_sender_can_sign() -> None:
    envelope, signature = signed(letter())
    assert is_from(KEYS["planner"], envelope, signature)
    assert not is_from(KEYS["writer"], envelope, signature)
    assert not is_from(KEYS["planner"], envelope, None)
