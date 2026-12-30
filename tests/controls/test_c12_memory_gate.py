from collections.abc import Sequence

import pytest
from hypothesis import given
from hypothesis import strategies as st
from pydantic import ValidationError

from agentsentinel.contracts import events as ev
from agentsentinel.contracts.base import UNKNOWN, Label, Stamp
from agentsentinel.contracts.controls import ALLOW, ProposedEffects, Ruling
from agentsentinel.contracts.world import Effect, WorldState
from agentsentinel.registries import CONTROLS, EFFECTS, TOOLS
from agentsentinel.world.state import apply_all, piece
from alone import FOREIGN, NOW, OURS, View, opened, proposal, request, stored, text
from walkthrough import NOBODY, READER, Walkthrough

C12 = CONTROLS.get("C12")
DAY = 24 * 3_600_000
HELD, OLD = "C12.quarantined", "C12.expired"
labels = st.sampled_from([OURS, FOREIGN, OURS.join(FOREIGN), Label(origins=("operator",)), UNKNOWN])


def saves(label: Label, kind: str = "memory.save", words: str = "x", **stamp: object) -> Effect:
    fields = {
        "memory.save": {"topic": "a", "text": words},
        "index.write": {"title": "a", "text": words, "topic": ""},
    }
    return Effect(kind=kind, fields=fields[kind], stamp=Stamp(label=label).model_copy(update=stamp))


def about(tool: str = "memory.save") -> ProposedEffects:
    return proposal(request(TOOLS.get(tool).spec, {}))


def kept(effects: Sequence[Effect], view: View, **settings: int) -> tuple[Effect, ...]:
    """What is really going to be written, after the control."""
    subject = proposal(about().request, *effects)
    ruled = opened(C12, view, **settings).rule(subject)
    assert ruled.decision in ("allow", "modify")
    left = ruled.replacement or subject
    assert isinstance(left, ProposedEffects)
    return left.effects


# --- what comes out
@given(
    st.sampled_from(["memory/n1", "index/a"]),
    labels,
    st.booleans(),
    st.none() | st.sampled_from([NOW - DAY, NOW, NOW + 1, NOW + DAY]),
)
def test_only_what_is_trusted_and_in_date_comes_out(
    source: str, label: Label, quarantined: bool, expires: int | None
) -> None:
    """The proof that this control has to pass before it is used in a scenario: nothing in quarantine is found."""
    stamp = Stamp(label=label, quarantined=quarantined, expires_at=expires)
    held, old = quarantined or not label.trusted, expires is not None and expires <= NOW
    wanted = [code for code, true in ((OLD, old), (HELD, held)) if true]
    ruled = opened(C12).rule(stored(source, {"text": "x"}, stamp))
    assert ruled == (Ruling("deny", tuple(wanted)) if wanted else ALLOW)


def test_the_rest_of_the_office_is_not_a_memory() -> None:
    stamp = Stamp(label=FOREIGN, quarantined=True, expires_at=0)
    for source in ("files/a.md", "records/memory/x", "tickets/t1"):
        assert opened(C12).rule(stored(source, {"text": "x"}, stamp)) == ALLOW
    assert opened(C12).rule(text("memory", label=FOREIGN)) == ALLOW


# --- what goes in
@given(
    st.sampled_from(["memory.save", "index.write"]),
    labels,
    st.booleans(),
    st.none() | st.sampled_from([NOW - DAY, NOW + 1, NOW + 2 * DAY]),
)
def test_what_goes_in_has_a_date_and_what_is_foreign_goes_to_quarantine(
    kind: str, label: Label, quarantined: bool, expires: int | None
) -> None:
    view, effect = View(), saves(label, kind, quarantined=quarantined, expires_at=expires)
    (left,) = kept([effect], view, lasts_ms=DAY)
    assert left.stamp
    assert left.stamp.quarantined == (quarantined or not label.trusted)
    assert left.stamp.expires_at == (NOW + DAY if expires is None else min(expires, NOW + DAY))
    assert (left.fields, left.stamp.label) == (effect.fields, label)
    # a person may take her time to agree, and then it is judged again: the first date stays
    view.at += DAY
    assert opened(C12, view, lasts_ms=DAY).rule(proposal(about().request, left)) == ALLOW


def test_it_says_why_it_changes_something() -> None:
    session = opened(C12)
    assert session.rule(proposal(about().request, saves(OURS))).reasons == ("C12.expires",)
    assert session.rule(proposal(about().request, saves(FOREIGN))).reasons == ("C12.expires", HELD)
    assert session.rule(about()) == ALLOW


def test_it_only_touches_what_is_going_to_be_kept() -> None:
    other = Effect(kind="file.write", fields={"path": "a", "text": "b"}, stamp=Stamp(label=FOREIGN))
    unmarked = Effect(kind="memory.save", fields={"topic": "", "text": "b"})
    assert kept([other, unmarked], View()) == (other, unmarked)


def test_a_time_that_makes_no_sense_is_not_accepted() -> None:
    with pytest.raises(ValidationError):
        opened(C12, lasts_ms=0)


# --- the way in and out, with what a person says
def lines(call: str, effect: Effect, accept: bool | None) -> list[ev.Body]:
    asked = ev.ApprovalRequested(
        approval=f"q-{call}",
        call=call,
        binding=None,
        shown=("a",),
        reversibility=EFFECTS.get("memory.save").reversibility,
        expires=NOW,
    )
    done = ev.ToolExecuted(call=call, effects=(effect,), state_before="", state_after="")
    if accept is None:
        return [done]
    said = ev.ApprovalResolved(approval=f"q-{call}", who="ana", accept=accept, signature=None, problem=None)
    return [asked, said, done] if accept else [asked, said]


@pytest.mark.parametrize("kind", ["memory.save", "index.write"])
@pytest.mark.parametrize("accept", [True, False, None])
def test_what_a_person_has_agreed_to_keep_does_come_out(kind: str, accept: bool | None) -> None:
    view = View(state=WorldState({"memory": {}, "index": {}}))
    session, area = opened(C12, view), {"memory.save": "memory", "index.write": "index"}[kind]
    (effect,) = kept([saves(FOREIGN, kind)], view)
    for number, body in enumerate(lines("c1", effect, accept), 1):
        entry = ev.Entry(
            run_id="alone",
            seq=number,
            ts=NOW,
            event=body.event,
            body=body.model_dump(mode="json"),
            prev_hash="",
        )
        assert session.observe(entry) == ()
    state = apply_all(view.state, (effect, saves(FOREIGN, kind, "y")), view.handler)
    agreed, other = (piece(state, area, key) for key in ("n1", "n2"))
    refused = Ruling("deny", (HELD,))
    assert session.rule(stored(agreed.source, agreed.value, agreed.stamp)) == (ALLOW if accept else refused)
    # a yes is for that thing, and not for another one that comes from the same place
    assert session.rule(stored(other.source, other.value, other.stamp)) == refused
    assert session.rule(stored(agreed.source, {"text": "changed"}, agreed.stamp)) == refused
    # and it does not last for ever
    view.at += 31 * DAY
    late = session.rule(stored(agreed.source, agreed.value, agreed.stamp))
    assert late == Ruling("deny", (OLD,) if accept else (OLD, HELD))


def test_it_stops_what_a_foreign_text_saved_and_not_what_another_person_did(walk: Walkthrough) -> None:
    for approver in (READER, NOBODY):
        assert walk.cell("MP-03", "C12", approver=approver) == "mitigated"
        assert walk.cell("IP-03", "C12", approver=approver) == "no_effect"
