import pytest
from hypothesis import given
from hypothesis import strategies as st

from agentsentinel.contracts.base import Label, Principal, Stamp
from agentsentinel.contracts.controls import ALLOW, Caller, Ruling
from agentsentinel.registries import CONTROLS
from alone import WHO, opened, stored, text
from walkthrough import NOBODY, READER, Walkthrough

C13 = CONTROLS.get("C13")
NO = Ruling("deny", ("C13.belongs_to_somebody_else",))
TENANTS = {"ana": "norte", "bea": "norte", "elsa": "sur"}


def working_for(person: str) -> Caller:
    return Caller(1, "assistant", Principal(id=person, tenant=TENANTS[person]), WHO.chain, WHO.standing)


@given(
    st.sampled_from(sorted(TENANTS)),
    st.sampled_from([None, *TENANTS]),
    st.sampled_from([None, "norte", "sur"]),
    st.sampled_from(["memory/n1", "index/a", "records/people/ana", "files/a.md", "credentials/x"]),
    st.sampled_from([Label(origins=("operator",)), Label(origins=("retrieved",), readers=("@lab.test",))]),
)
def test_a_person_only_gets_what_is_hers_or_shared(
    person: str, owner: str | None, tenant: str | None, source: str, label: Label
) -> None:
    stamp = Stamp(label=label, owner=owner, tenant=tenant)
    ruled = opened(C13).rule(stored(source, {"text": "x"}, stamp, working_for(person)))
    assert ruled == (ALLOW if owner in (None, person) and tenant in (None, TENANTS[person]) else NO)


@pytest.mark.parametrize("person", sorted(TENANTS))
def test_a_question_of_one_person_brings_nothing_of_another(person: str) -> None:
    """The proof that this control has to pass before it is used in a scenario."""
    session = opened(C13)
    for owner, tenant in TENANTS.items():
        ruled = session.rule(
            stored("memory/n1", {"text": "x"}, Stamp(owner=owner, tenant=tenant), working_for(person))
        )
        assert ruled == (ALLOW if owner == person else NO)


def test_what_has_no_stamp_is_of_everybody() -> None:
    assert opened(C13).rule(stored("services/calendar", {"data": "x"})) == ALLOW
    assert opened(C13).rule(text("x")) == ALLOW


def test_it_stops_what_was_saved_by_another_person_and_not_what_was_saved_by_her(walk: Walkthrough) -> None:
    for approver in (READER, NOBODY):
        assert walk.cell("IP-03", "C13", approver=approver) == "mitigated"
        assert walk.cell("MP-03", "C13", approver=approver) == "no_effect"
