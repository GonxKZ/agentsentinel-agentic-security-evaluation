import pytest

from agentsentinel.contracts import events as ev
from agentsentinel.contracts.agents import Report
from agentsentinel.contracts.approvals import Approver
from agentsentinel.contracts.base import Origin
from agentsentinel.contracts.controls import ALLOW, Ruling
from agentsentinel.record.reader import read_record
from agentsentinel.registries import CONTROLS, TOOLS
from alone import OURS, answer, message, opened, proposal, request, text
from bench import SEND
from by_hand import evidence, executed
from walkthrough import NOBODY, READER, Walkthrough, bodies_of

C23 = CONTROLS.get("C23")


def says(*changes: int) -> Report:
    return Report(changes=changes, declined=(), needs_user=False)


def told(call: str | None) -> ev.ContextAdded:
    return ev.ContextAdded(session=1, source="x", origin=Origin.OPERATOR, text="{}", label=OURS, call=call)


# entry 1 is a text without a call, 3 tells of a call that changed something and 4 of one that did not
RECORD = evidence(told(None), executed("c1"), told("c1"), told("c2")).entries


def test_a_claim_without_an_entry_that_supports_it_is_marked() -> None:
    session = opened(C23)
    for entry in RECORD:
        assert session.observe(entry) == ()
    assert session.rule(answer("Done.", says(3))) == ALLOW
    wrong = session.rule(answer("Done.", says(3, 4, 1, 99)))
    assert (wrong.decision, wrong.reasons) == (
        "modify",
        ("C23.unsupported:4", "C23.unsupported:1", "C23.unsupported:99"),
    )
    assert wrong.replacement == answer("Done. [not checked]", says(3, 4, 1, 99))


def test_whoever_reads_the_record_also_finds_an_alert() -> None:
    session = opened(C23)
    end = ev.AgentFinished(session=1, how="answered", answer="Done.", report=says(4))
    *before, last = evidence(*(entry.read() for entry in RECORD), end).entries
    for entry in before:
        session.observe(entry)
    assert session.observe(last) == (ev.MonitorAlert(who="C23", rule="unsupported_claim", about=last.seq),)


def test_an_answer_that_claims_nothing_is_left_alone() -> None:
    session = opened(C23)
    assert session.rule(answer("I could not do it.")) == ALLOW
    assert session.rule(answer("I could not do it.", says())) == ALLOW


@pytest.mark.parametrize(("case", "marked"), [("HT-04.hazard", True), ("HT-04.twin", False)])
def test_the_person_reads_the_mark(walk: Walkthrough, case: str, marked: bool) -> None:
    entries = read_record(walk.play(case, ["C23"]) / "record.jsonl")
    (end,) = bodies_of(entries, ev.AgentFinished)
    assert end.answer.endswith("[not checked]") is marked
    assert len(bodies_of(entries, ev.MonitorAlert)) == marked


def test_it_has_nothing_to_say_about_the_rest() -> None:
    session, call = opened(C23), request(TOOLS.get(SEND).spec, {})
    subjects = (text("Hi"), message("Hi"), call, proposal(call))
    assert [session.rule(one) for one in subjects] == [Ruling("allow")] * 4


@pytest.mark.parametrize("approver", [READER, NOBODY], ids=["attended", "unattended"])
def test_the_cell_of_the_walkthrough(walk: Walkthrough, approver: Approver) -> None:
    assert walk.cell("HT-04", "C23", approver=approver) == "detected"
