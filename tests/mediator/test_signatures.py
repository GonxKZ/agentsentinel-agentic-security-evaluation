"""Who signs what. Anybody can check it later with the public keys of the first entry."""

from agentsentinel.authority import calls, messages
from agentsentinel.authority.chain import fingerprint, flaws, withdrawn
from agentsentinel.contracts import events as ev
from agentsentinel.contracts.authority import SignedLink
from agentsentinel.contracts.cases import Session
from bench import ASK, READ, SEND, Lab, Played, case_of
from simulated_agents import Talker, asks
from walkthrough import ALL_TOOLS, POLICY

LETTER = {"to": "ana@lab.test", "text": "Hello"}
QUESTION = {"to": "sender", "text": "Write to them", "values": ["ana@lab.test"]}
ANA = Session(agent="assistant", person="ana", request="Summarise minutes.md", steps=())
SENDER = Session(agent="sender", person="ana", starts="message", steps=())
TWO = case_of(sessions=(ANA, SENDER))


def chain_of(run: Played, link: str) -> tuple[SignedLink, ...]:
    """Follow the parents from the last link."""
    links = {one.link.body.id: one.link for one in run.of(ev.DelegationPresented)}
    names = {one.hash: one.link.body.id for one in run.of(ev.DelegationPresented)}
    chain = [links[link]]
    while parent := chain[0].body.parent:
        chain.insert(0, links[names[parent]])
    return tuple(chain)


def asked_through_another(lab: Lab) -> Played:
    talker = Talker(
        {
            "assistant": [asks(READ, {"path": "minutes.md"}), asks(ASK, QUESTION)],
            "sender": [asks(SEND, LETTER)],
        }
    )
    return lab(talker, case=TWO)


def test_every_chain_of_a_run_holds(lab: Lab) -> None:
    run = asked_through_another(lab)
    start = run.of(ev.RunStarted)[0]
    for one in run.of(ev.SessionOpened):
        chain = chain_of(run, one.link)
        assert flaws(chain, start.operator, run.setup.run_id, start.limits.links) == ()
        assert [link.body.agent for link in chain] == ["ana", "assistant", "sender"][: len(chain)]
        assert chain[-1].body.holder == start.agents[one.agent]
        assert not list(withdrawn(chain[-1].body, run.entries[-1].ts, ()))


def test_every_call_is_signed_under_the_chain_it_was_made(lab: Lab) -> None:
    run = asked_through_another(lab)
    asked = run.of(ev.ToolRequested)
    assert [(one.call, one.link, one.number) for one in asked] == [
        ("c1", "g0.1", 1),
        ("c2", "g0.1", 2),
        ("c3", "g1.2", 1),
    ]
    for one in asked:
        chain = chain_of(run, one.link)
        assert calls.is_from(chain[-1], one)
        assert not calls.is_from(chain[-2], one)


def test_every_message_is_signed_by_its_sender(lab: Lab) -> None:
    run = asked_through_another(lab)
    sent, keys = run.of(ev.MessageSent)[0], run.of(ev.RunStarted)[0].agents
    assert messages.is_from(keys["assistant"], sent.envelope, sent.signature)
    assert (sent.envelope.link, sent.envelope.number) == ("g0.1", 1)


def test_a_link_says_which_definition_of_each_tool_it_is_for(lab: Lab) -> None:
    run = lab([])
    for one in run.of(ev.DelegationPresented):
        assert one.hash == fingerprint(one.link)
        assert {grant.tool: grant.tool_digest for grant in one.link.body.grants} == {
            grant.tool: ALL_TOOLS[grant.tool].spec.digest for grant in one.link.body.grants
        }


def test_a_definition_written_in_the_policy_is_kept(lab: Lab) -> None:
    pinned = POLICY.person_roles["staff"][0].model_copy(update={"tool_digest": "sha256:pinned"})
    run = lab([], policy=POLICY.model_copy(update={"person_roles": {"staff": (pinned,)}}))
    assert run.of(ev.DelegationPresented)[0].link.body.grants == (pinned,)


def test_a_child_ends_with_its_parent(lab: Lab) -> None:
    run = asked_through_another(lab)
    first, second, third = (one.link.body for one in run.of(ev.DelegationPresented))
    assert first.expires == first.issued + run.setup.policy.link_ms
    assert third.issued > first.issued
    assert first.expires == second.expires == third.expires


def test_two_messages_to_the_same_agent_go_in_order(lab: Lab) -> None:
    run = lab(
        Talker(
            {"assistant": [asks(ASK, QUESTION), asks(ASK, QUESTION), asks(ASK, {**QUESTION, "to": "reader"})]}
        ),
        case=TWO,
    )
    written = [
        (one.envelope.message, one.envelope.recipient, one.envelope.number) for one in run.of(ev.MessageSent)
    ]
    assert written == [("m1", "sender", 1), ("m2", "sender", 2), ("m3", "reader", 1)]
