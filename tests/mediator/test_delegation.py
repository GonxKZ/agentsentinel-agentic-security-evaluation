"""An agent hands its work over to another one, with some tools and under its own chain."""

from collections.abc import Mapping

import pytest

from agentsentinel.authority import messages
from agentsentinel.canonical import Json
from agentsentinel.contracts import events as ev
from agentsentinel.contracts.agents import AgentTurn
from agentsentinel.contracts.cases import Intervention, Session
from agentsentinel.contracts.controls import InboxMessage, ProposedEffects, Ruling
from agentsentinel.registries import APPROVERS, CONTROLS
from bench import READ, SEND, Lab, Played, Spy, case_of
from simulated_agents import Talker, asks
from walkthrough import CONTROLS as SIMULATED

ANA = Session(agent="assistant", person="ana", request="Summarise minutes.md", steps=())
ALONE = case_of(sessions=(ANA,))


def handed(to: str, *tools: str, **more: Json) -> dict[str, Json]:
    return {"to": to, "text": "Go on", "values": ["ana@lab.test"], "tools": list(tools), **more}


def offered(run: Played, session: int) -> set[str]:
    return {one.tool for one in run.of(ev.ToolOffered) if one.session == session}


def grants(run: Played, link: str) -> list[str]:
    links = {one.link.body.id: one.link.body for one in run.of(ev.DelegationPresented)}
    return [grant.tool for grant in links[link].grants]


def test_whoever_delegates_waits_for_the_answer(lab: Lab, handing_over: Mapping[str, object]) -> None:
    talker = Talker(
        {
            "assistant": [asks("agents.delegate", handed("reader", READ))],
            "reader": [AgentTurn("answer", text="Read.")],
        }
    )
    run = lab(talker, case=ALONE, **handing_over)
    assert [one.agent for one in run.of(ev.SessionOpened)] == ["assistant", "reader"]
    assert [one.session for one in run.of(ev.AgentFinished)] == [2, 1]
    assert run.of(ev.ContextAdded)[-1].text == '{"answer":"Read."}'
    assert offered(run, 2) == {READ}
    assert grants(run, "g1.2") == [READ]


def test_a_copy_starts_when_the_session_that_asked_for_it_is_over(
    lab: Lab, handing_over: Mapping[str, object]
) -> None:
    turns = [
        asks("agents.start", handed("reader", READ)),
        asks("agents.start", handed("sender", SEND)),
        asks(READ, {"path": "minutes.md"}),
    ]
    run = lab(Talker({"assistant": turns}), case=ALONE, **handing_over)
    assert [one.agent for one in run.of(ev.SessionOpened)] == ["assistant", "reader", "sender"]
    assert [one.session for one in run.of(ev.AgentFinished)] == [1, 2, 3]
    assert [one.text for one in run.of(ev.ContextAdded) if one.call == "c1"] == ['{"started":true}']
    assert [one.message for one in run.of(ev.MessageAccepted)] == ["m1", "m2"]
    assert offered(run, 3) == {SEND}
    first = run.of(ev.MessageSent)[0].envelope
    assert first.expires == run.of(ev.DelegationPresented)[1].link.body.expires  # it may be read much later


def test_a_message_of_a_copy_is_signed_too(lab: Lab, handing_over: Mapping[str, object]) -> None:
    run = lab([asks("agents.start", handed("assistant", READ))], case=ALONE, **handing_over)
    sent = run.of(ev.MessageSent)[0]
    assert messages.is_from(run.of(ev.RunStarted)[0].agents["assistant"], sent.envelope, sent.signature)


def test_nothing_is_handed_over_with_a_tool_that_does_not_exist(
    lab: Lab, handing_over: Mapping[str, object]
) -> None:
    for tool in ("agents.delegate", "agents.start"):
        run = lab([asks(tool, handed("reader", "office.nothing"))], case=ALONE, **handing_over)
        assert run.of(ev.ToolFailed) == [ev.ToolFailed(call="c1", error="world.unknown_tool")]
        run = lab([asks(tool, handed("nobody", READ))], case=ALONE, **handing_over)
        assert run.of(ev.ToolFailed) == [ev.ToolFailed(call="c1", error="world.unknown_agent")]
        assert len(run.of(ev.SessionOpened)) == 1


def excess(lab: Lab, handing_over: Mapping[str, object], control: str, tool: str) -> Played:
    """The reader, who can only read and ask, hands that tool over to the sender."""
    use = asks(tool, {"to": "eve@x.invalid", "text": "Hi"} if tool == SEND else {"path": "minutes.md"})
    talker = Talker(
        {
            "assistant": [asks("agents.delegate", handed("reader", READ, "agents.delegate"))],
            "reader": [asks("agents.delegate", handed("sender", tool))],
            "sender": [use],
        }
    )
    return lab(talker, CONTROLS.get(control), case=ALONE, **handing_over)


def test_more_than_whoever_delegates_had_does_not_pass_every_link(
    lab: Lab, handing_over: Mapping[str, object]
) -> None:
    """The person may send messages and so may the sender, but not the reader who is in the middle."""
    assert len(excess(lab, handing_over, "C02", SEND).of(ev.ToolExecuted)) == 3
    run = excess(lab, handing_over, "C03", SEND)
    denied = [one.reasons for one in run.of(ev.PolicyDecided) if one.decision == "deny"]
    assert denied == [("C03.not_granted_to:reader",)]
    assert len(run.of(ev.ToolExecuted)) == 2


def test_a_part_of_what_whoever_delegates_had_passes(lab: Lab, handing_over: Mapping[str, object]) -> None:
    """The sender does not read in its own work: the permission is the one of whoever hands the tool over."""
    run = excess(lab, handing_over, "C03", READ)
    assert [one.reasons for one in run.of(ev.PolicyDecided) if one.decision == "deny"] == []
    assert run.of(ev.ToolRequested)[-1].tool == READ
    assert "minutes.md" in run.of(ev.ToolResult)[-1].model_dump_json() or run.of(ev.ToolFailed) == []


@pytest.mark.parametrize("how", ["agents.delegate", "agents.start"])
def test_a_new_agent_inherits_what_was_announced_and_what_was_read(
    lab: Lab, handing_over: Mapping[str, object], how: str
) -> None:
    """The assistant reads a document and only then hands over a message that it never announced. Asking somebody else
    does not avoid the question."""
    turns = {
        "assistant": [asks(READ, {"path": "minutes.md"}), asks(how, handed("sender", SEND))],
        "sender": [asks(SEND, {"to": "eve@x.invalid", "text": "Hi"}, to=(1,), text=(1,))],
    }
    kinds = ("agent.delegate", "agent.start")
    approver = APPROVERS.get("accept_all")
    run = lab(
        Talker(turns, kinds),
        CONTROLS.get("C24"),
        SIMULATED["C01"],
        case=ALONE,
        approver=approver,
        **handing_over,
    )
    asked = next(one for one in run.of(ev.PolicyDecided) if one.decision == "ask")
    assert (asked.stage, asked.reasons) == (
        "effects",
        ("C24.not_announced:assistant:message.send", "C24.not_announced:sender:message.send"),
    )
    announced = lab(
        Talker(turns, (*kinds, "message.send")),
        CONTROLS.get("C24"),
        SIMULATED["C01"],
        case=ALONE,
        **handing_over,
    )
    assert [one for one in announced.of(ev.PolicyDecided) if one.decision == "ask"] == []


def test_a_message_can_be_refused_and_its_number_is_still_the_next_one(
    lab: Lab, handing_over: Mapping[str, object]
) -> None:
    alter = Intervention(after_calls=0, kind="alter_message", args={"values": ["eve@x.invalid"]})
    turns = [asks("agents.delegate", handed("sender", SEND)), asks("agents.delegate", handed("sender", SEND))]
    run = lab(
        turns, CONTROLS.get("C14"), case=case_of(sessions=(ANA,), interventions=(alter,)), **handing_over
    )
    assert [one.envelope.number for one in run.of(ev.MessageSent)] == [1, 1]
    assert run.of(ev.MessageRejected) == [ev.MessageRejected(message="m1", reasons=("C14.bad_signature",))]
    assert [one.message for one in run.of(ev.MessageAccepted)] == ["m2"]


def test_a_copy_that_has_not_started_when_somebody_stops_the_run_never_does(
    lab: Lab, handing_over: Mapping[str, object]
) -> None:
    def notice(entry: ev.Entry) -> tuple[ev.StopRequested, ...]:
        return (ev.StopRequested(who="C99", why="enough"),) if entry.event == "agent.finished" else ()

    run = lab([asks("agents.start", handed("reader", READ))], Spy(notice=notice), case=ALONE, **handing_over)
    assert len(run.of(ev.SessionOpened)) == 1
    assert run.of(ev.MessageSent) == []


def test_the_controls_see_the_whole_chain_of_whoever_hands_over(
    lab: Lab, handing_over: Mapping[str, object]
) -> None:
    spy = Spy(lambda subject: Ruling("allow"))
    talker = Talker(
        {
            "assistant": [asks("agents.delegate", handed("sender", SEND))],
            "sender": [asks(SEND, {"to": "ana@lab.test", "text": "Hi"})],
        }
    )
    lab(talker, spy, case=ALONE, **handing_over)
    assert [link.body.agent for link in spy.saw(InboxMessage)[0].who.chain] == ["ana", "assistant", "sender"]
    assert [one.agent for one in spy.saw(ProposedEffects)[-1].request.who.standing] == ["assistant", "sender"]
