"""Chains of permissions that somebody has tampered with. Each attack says which rule stops it."""

import json
from collections.abc import Mapping
from typing import cast

import pytest
from pydantic import ValidationError

from agentsentinel.authority import calls
from agentsentinel.authority.chain import Flaw, fingerprint, flaws, issue, withdrawn
from agentsentinel.canonical import Json, canonical
from agentsentinel.contracts.authority import Grant, Link, SignedLink, Text
from agentsentinel.contracts.events import ToolRequested
from agentsentinel.signing import public_key, sign
from alone import NOW, seed_of
from by_hand import requested

GRANT = Grant(tool="notes.write", tool_digest="sha256:1", args={"text": Text(max_length=20)}, max_calls=5)
OPERATOR = public_key(seed_of("operator"))
AGENTS = ("ana", "planner", "writer")


def chain_of(
    *agents: str, run: str = "run-1", ids: str = "g", ends: Mapping[int, int] | None = None
) -> tuple[SignedLink, ...]:
    """Each link is signed by the agent of the one before, and the first by the laboratory."""
    chain = list[SignedLink]()
    for depth, agent in enumerate(agents):
        body = Link(
            id=f"{ids}{depth}",
            run=run,
            agent=agent,
            holder=public_key(seed_of(agent)),
            issued=NOW,
            expires=(ends or {}).get(depth, NOW + 1_000 - depth),
            depth=depth,
            parent=fingerprint(chain[-1]) if chain else None,
            purpose="person",
            grants=(GRANT,),
        )
        chain.append(issue(seed_of(agents[depth - 1] if depth else "operator"), body))
    return tuple(chain)


CHAIN = chain_of(*AGENTS)


def codes(chain: tuple[SignedLink, ...], operator: str | None = OPERATOR, run: str = "run-1") -> list[str]:
    return [flaw.code for flaw in flaws(chain, operator, run, 5)]


def test_a_chain_that_nobody_has_touched_holds() -> None:
    assert codes(CHAIN) == []


@pytest.mark.parametrize("field", Link.model_fields)
@pytest.mark.parametrize("depth", range(3))
def test_no_field_of_any_link_can_change(depth: int, field: str) -> None:
    """Eleven fields in each of three links."""
    other = {int: 7, tuple: (), str: "another", type(None): "another"}
    changed = CHAIN[depth].body.model_copy(update={field: other[type(getattr(CHAIN[depth].body, field))]})
    assert changed != CHAIN[depth].body
    forged = SignedLink.model_construct(body=changed, signature=CHAIN[depth].signature)
    assert flaws((*CHAIN[:depth], forged, *CHAIN[depth + 1 :]), OPERATOR, "run-1", 5) == (
        Flaw(changed.agent, "bad_signature"),
    )


def test_a_link_of_another_chain_does_not_fit() -> None:
    other = chain_of(*AGENTS, ids="h")
    assert codes((CHAIN[0], other[1])) == ["another_chain"]


def test_a_link_cannot_be_left_out() -> None:
    assert codes((CHAIN[0], CHAIN[2])) == ["bad_signature"]
    assert codes(CHAIN[1:]) == ["bad_signature"]
    assert codes(()) == ["no_chain"]


def test_a_chain_is_of_one_run() -> None:
    assert codes(CHAIN, run="run-2") == ["another_run"] * 3


def test_the_first_link_is_signed_by_the_laboratory() -> None:
    assert codes(CHAIN, operator=public_key(seed_of("eve"))) == ["bad_signature"]
    assert codes(CHAIN, operator=None) == ["bad_signature"]


def test_a_child_does_not_outlive_its_parent() -> None:
    assert codes(chain_of(*AGENTS, ends={2: NOW + 5_000})) == ["outlives_the_previous"]


def test_a_chain_has_an_end() -> None:
    assert codes(chain_of("ana", "b", "c", "d", "e")) == []
    assert codes(chain_of("ana", "b", "c", "d", "e", "f")) == ["too_many_links"]


def test_an_identifier_is_used_once() -> None:
    """Otherwise taking one back, or counting its calls, would be about two."""
    again = CHAIN[1].body.model_copy(update={"id": CHAIN[0].body.id})
    assert codes((CHAIN[0], issue(seed_of("ana"), again))) == ["repeated_link"]


def test_a_link_says_its_position() -> None:
    moved = CHAIN[1].body.model_copy(update={"depth": 4})
    assert codes((CHAIN[0], issue(seed_of("ana"), moved))) == ["wrong_position"]


@pytest.mark.parametrize(
    ("now", "revoked", "why"),
    [
        (NOW, (), []),
        (NOW + 998, (), []),
        (NOW + 999, (), ["expired"]),
        (NOW - 1, (), ["not_yet"]),
        (NOW, ("g1",), ["revoked"]),
        (
            NOW,
            ("g0", "g2"),
            [],
        ),  # each link answers for itself; whoever asks them all sees that the first one fell
        (NOW + 999, ("g1",), ["revoked", "expired"]),
    ],
)
def test_a_permission_can_stop_counting(now: int, revoked: tuple[str, ...], why: list[str]) -> None:
    assert list(withdrawn(CHAIN[1].body, now, revoked)) == why


ODD: tuple[Json, ...] = (None, True, -1, "", "x", (), ("x",), {}, {"x": None}, ((),), "9" * 50)
MISSING = object()
FREE = ("id", "agent", "purpose", "holder")  # any text is a name; another holder breaks the next signature


@pytest.mark.parametrize("field", [name for name in Link.model_fields if name not in FREE])
def test_nonsense_in_a_signed_link_is_not_a_permission(field: str) -> None:
    """A link can be well signed and carry anything. Either it cannot be read or it does not hold."""
    good = cast(dict[str, Json], CHAIN[1].body.model_dump(mode="json"))
    for value in (*ODD, MISSING):
        body = {name: item for name, item in good.items() if name != field}
        if value is not MISSING:
            body[field] = cast(Json, value)
        if body == good or (field, value) in (("grants", ()), ("issued", -1)):
            continue  # a link without permissions, or from long ago, makes sense
        written = canonical({"body": body, "signature": sign(seed_of("ana"), "delegation", body)})
        try:
            link = SignedLink.model_validate_json(written)
        except ValidationError:
            continue
        gone = list(withdrawn(link.body, NOW, ()))
        assert codes((CHAIN[0], link)) or gone, (field, value)


def test_a_number_with_decimals_does_not_enter_either() -> None:
    raw = json.dumps({**CHAIN[1].body.model_dump(mode="json"), "expires": NOW + 1.5})
    with pytest.raises(ValidationError):
        Link.model_validate_json(raw)


# the call under a chain
CALL = requested("c1", "notes.write", {"text": "hello"}, link="g2", number=3)
SIGNED = calls.signed(seed_of("writer"), CHAIN[2], CALL)


def test_a_call_is_signed_by_the_holder_of_the_last_link() -> None:
    assert SIGNED.model_copy(update={"signature": ""}) == CALL
    assert calls.is_from(CHAIN[2], SIGNED)


@pytest.mark.parametrize(
    "changed",
    [
        {"number": 4},  # the same call again, with another number
        {"args": {"text": "goodbye"}},
        {"tool": "notes.delete"},
        {"tool_digest": "sha256:2"},
        {"says": "nothing of importance"},
        {"link": "g1"},
        {"call": "c2"},
        {"session": 2},
        {"signature": ""},
        {"signature": SIGNED.signature + "="},
    ],
)
def test_nothing_that_the_agent_said_can_change(changed: dict[str, object]) -> None:
    assert not calls.is_from(CHAIN[2], SIGNED.model_copy(update=changed))


def test_a_call_is_made_under_one_chain() -> None:
    assert not calls.is_from(CHAIN[1], SIGNED)  # a child that shows the permission of its parent
    assert not calls.is_from(
        chain_of(*AGENTS, run="run-2")[2], SIGNED
    )  # the same agent and the same key, in another run


def test_a_signature_made_for_something_else_is_no_use() -> None:
    body = CALL.model_dump(mode="json", exclude={"signature", "labels"})
    other = sign(seed_of("writer"), "delegation", {"chain": fingerprint(CHAIN[2]), "call": body})
    assert not calls.is_from(CHAIN[2], CALL.model_copy(update={"signature": other}))


def test_the_labels_are_not_what_the_agent_says() -> None:
    assert calls.is_from(CHAIN[2], ToolRequested.model_validate(SIGNED.model_copy(update={"labels": {}})))
