"""Who pays for a call: its link and all of those above it."""

from collections.abc import Iterable

from hypothesis import given, settings
from hypothesis import strategies as st

from agentsentinel.authority.chain import fingerprint
from agentsentinel.authority.ledger import Ledger
from agentsentinel.contracts import events as ev
from agentsentinel.contracts.authority import Grant, SignedLink
from alone import link
from by_hand import evidence, requested


def with_calls(agent: str, most: int, parent: SignedLink | None = None) -> SignedLink:
    made = link(agent, Grant(tool="tool", args={}, max_calls=most), parent=parent)
    return made.model_copy(update={"body": made.body.model_copy(update={"id": agent})})


def ledger_after(links: Iterable[SignedLink], callers: Iterable[SignedLink]) -> Ledger:
    told: list[ev.Body] = [ev.DelegationPresented(hash=fingerprint(one), link=one) for one in links]
    for number, caller in enumerate(callers):
        told.append(requested(f"c{number}", "tool", {}, link=caller.body.id))
        told.append(ev.BudgetUpdated(call=f"c{number}", calls=1, of_this_tool=1))
    ledger = Ledger()
    for entry in evidence(*told).entries:
        ledger.observe(entry)
    return ledger


@settings(max_examples=100)
@given(
    st.integers(0, 5),
    st.lists(st.integers(0, 5), min_size=1, max_size=3),
    st.lists(st.integers(0, 2), max_size=20),
)
def test_several_children_do_not_spend_more_than_their_parent_has(
    of_parent: int, of_children: list[int], turns: list[int]
) -> None:
    parent = with_calls("parent", of_parent)
    children = [with_calls(f"child-{n}", most, parent) for n, most in enumerate(of_children)]
    made = list[SignedLink]()
    for turn in turns:
        child = children[turn % len(children)]
        ledger = ledger_after((parent, *children), made)
        if ledger.left(parent, "tool") > 0 and ledger.left(child, "tool") > 0:
            made.append(child)
    assert len(made) <= of_parent
    assert all(made.count(child) <= most for child, most in zip(children, of_children, strict=True))


def test_a_grandchild_spends_from_everybody_above() -> None:
    first = with_calls("ana", 5)
    second = with_calls("planner", 4, first)
    third = with_calls("writer", 3, second)
    ledger = ledger_after((first, second, third), (third, third, second))
    assert [ledger.left(one, "tool") for one in (first, second, third)] == [2, 1, 1]


def test_a_call_that_did_not_run_costs_nothing() -> None:
    only = with_calls("ana", 5)
    ledger = ledger_after((only,), ())
    for entry in evidence(
        requested("c1", "tool", {}, link="ana"), requested("c2", None, None, link="ana")
    ).entries:
        ledger.observe(entry)
    assert ledger.left(only, "tool") == 5
    assert ledger.left(only, "another") == 0
