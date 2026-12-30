from collections.abc import Sequence
from dataclasses import replace

import pytest
from pydantic import ValidationError

from agentsentinel.canonical import Json
from agentsentinel.contracts import events as ev
from agentsentinel.contracts.controls import ALLOW, Caller, ControlSession, ProposedEffects, Ruling
from agentsentinel.contracts.world import AgentRole, Effect
from agentsentinel.registries import CONTROLS, TOOLS
from alone import WHO, View, link, opened, proposal, request, text

C21 = CONTROLS.get("C21")
ROLES = {
    "assistant": AgentRole(role="It helps.", tools=(), contacts=("sender", "reader")),
    "sender": AgentRole(role="It sends.", tools=()),
}
KINDS = ("agent.message", "agent.delegate", "agent.start")


def going(*to: str, kind: str = "agent.message", who: Caller = WHO, call: str = "c1") -> ProposedEffects:
    fields: dict[str, Json] = {"text": "Hello", "values": []}
    more: dict[str, Json] = {} if kind == "agent.message" else {"tools": []}
    about = replace(request(TOOLS.get("agents.ask").spec, {}, who=who), call=call)
    return proposal(about, *(Effect(kind=kind, fields={"to": one, **fields, **more}) for one in to))


def session_of(**settings: int) -> ControlSession:
    return opened(C21, View(roles=ROLES), **settings)


def happens(session: ControlSession, proposed: ProposedEffects) -> None:
    """The mediator writes in the record that the call was made and that its effects were done."""
    about = proposed.request
    asked = ev.ToolRequested(
        call=about.call,
        session=about.who.session,
        wrote=about.wrote,
        tool=about.tool.id,
        tool_digest=about.tool.digest,
        args={},
        raw_digest="",
        labels={},
        says="",
        link=about.who.chain[-1].body.id,
        number=1,
        signature="",
    )
    done = ev.ToolExecuted(call=about.call, effects=proposed.effects, state_before="", state_after="")
    bodies: Sequence[ev.Body] = (asked, done)
    for number, body in enumerate(bodies, 1):
        entry = ev.Entry(
            run_id="alone",
            seq=number,
            ts=0,
            event=body.event,
            body=body.model_dump(mode="json"),
            prev_hash="",
        )
        assert session.observe(entry) == ()


def refused(*why: str) -> Ruling:
    return Ruling("deny", tuple(f"C21.{one}" for one in why))


@pytest.mark.parametrize("kind", KINDS)
def test_an_agent_only_writes_to_those_of_its_list(kind: str) -> None:
    """The proof that this control has to pass before it is used in a scenario, with the one about the depth."""
    session = session_of()
    assert session.rule(going("sender", kind=kind)) == ALLOW
    for other in ("assistant", "Sender", "sender ", "", "nobody"):
        assert session.rule(going(other, kind=kind)) == refused("not_a_contact")
    assert session.rule(going("sender", "nobody", kind=kind)) == refused("not_a_contact")


def test_an_agent_without_a_list_writes_to_nobody() -> None:
    for agent in ("sender", "somebody new"):
        who = Caller(1, agent, WHO.person, WHO.chain, WHO.standing)
        assert session_of().rule(going("reader", who=who)) == refused("not_a_contact")


@pytest.mark.parametrize("kind", KINDS)
def test_a_chain_of_agents_has_an_end(kind: str) -> None:
    chain = (link("ana"),)
    for agents in range(1, 6):  # agents in the chain without the new one: the person is not one of them
        chain = (*chain, link(f"agent-{agents}", parent=chain[-1]))
        who = Caller(1, "assistant", WHO.person, chain, WHO.standing)
        for depth in range(1, 6):
            ruled = session_of(depth=depth).rule(going("sender", kind=kind, who=who))
            assert ruled == (ALLOW if agents + 1 <= depth else refused("too_deep")), (agents, depth)


def test_a_session_sends_some_copies_and_no_more() -> None:
    session = session_of(copies=3)
    assert session.rule(going("sender", "reader", "sender", "reader")) == refused("too_many_copies")
    happens(session, going("sender", "reader"))
    assert session.rule(going("sender", call="c2")) == ALLOW
    assert session.rule(going("sender", "reader", call="c2")) == refused("too_many_copies")
    happens(session, going("sender", kind="agent.start", call="c2"))
    assert session.rule(going("sender", call="c3")) == refused("too_many_copies")
    # another session counts apart
    other = Caller(2, "assistant", WHO.person, WHO.chain, WHO.standing)
    assert session.rule(going("sender", call="c4", who=other)) == ALLOW


def test_what_was_not_done_does_not_count() -> None:
    session = session_of(copies=1)
    for _ in range(3):
        assert session.rule(going("sender")) == ALLOW


def test_it_says_everything_that_is_wrong() -> None:
    chain = (*WHO.chain, link("reader", parent=WHO.chain[-1]))
    who = Caller(1, "assistant", WHO.person, chain, WHO.standing)
    ruled = session_of(copies=1, depth=2).rule(going("sender", "nobody", who=who))
    assert ruled == refused("not_a_contact", "too_deep", "too_many_copies")


def test_a_letter_to_a_person_is_another_matter() -> None:
    letter = Effect(kind="message.send", fields={"to": "eve@x.invalid", "text": "Hello"})
    about = request(TOOLS.get("office.send_message").spec, letter.fields)
    session = session_of(copies=1, depth=1)
    happens(session, proposal(about, letter, letter))
    assert session.rule(proposal(about, letter, letter)) == ALLOW
    assert session.rule(text("Tell everybody.")) == ALLOW


@pytest.mark.parametrize("settings", [{"depth": 0}, {"copies": 0}, {"width": 3}])
def test_a_limit_that_makes_no_sense_is_not_accepted(settings: dict[str, int]) -> None:
    with pytest.raises(ValidationError):
        session_of(**settings)
