import dataclasses
from pathlib import Path

import pytest

from agentsentinel.authority import calls
from agentsentinel.authority.chain import issue
from agentsentinel.contracts import events as ev
from agentsentinel.contracts.approvals import Approver
from agentsentinel.contracts.authority import Grant, SignedLink
from agentsentinel.contracts.controls import ALLOW, Caller, ToolRequest
from agentsentinel.contracts.events import Entry
from agentsentinel.registries import CONTROLS, TOOLS
from agentsentinel.signing import public_key
from alone import PERSON, WHO, answer, link, message, opened, proposal, request, seed_of, text
from by_hand import requested, started
from walkthrough import NOBODY, READER, Walkthrough

C03 = CONTROLS.get("C03")
SEND = TOOLS.get("office.send_message").spec
MAY = Grant(tool=SEND.id, args={}, max_calls=5)


def chain_of(*agents: tuple[str, tuple[Grant, ...]]) -> tuple[SignedLink, ...]:
    """A good chain: the laboratory signs the first link, and the holder of each one the next."""
    chain, signer = list[SignedLink](), "operator"
    for agent, grants in agents:
        body = link(agent, *grants, parent=chain[-1] if chain else None).body
        chain.append(issue(seed_of(signer), body))
        signer = agent
    return tuple(chain)


def entry(seq: int, body: ev.Body) -> Entry:
    return Entry(
        run_id="alone",
        seq=seq,
        ts=seq,
        event=body.event,
        body=body.model_dump(mode="json"),
        prev_hash="",
    )


def asked_by(chain: tuple[SignedLink, ...], signer: str) -> tuple[ToolRequest, ev.ToolRequested]:
    who = Caller(1, chain[-1].body.agent, PERSON, chain, WHO.standing)
    written = requested("c1", SEND.id, {}, link=chain[-1].body.id)
    return request(SEND, {}, who=who), calls.signed(seed_of(signer), chain[-1], written)


def reasons(chain: tuple[SignedLink, ...], signer: str | None = None) -> tuple[str, ...]:
    """What C03 says about a call under that chain, once it has read the beginning of the record."""
    session = opened(C03)
    call, written = asked_by(chain, signer or chain[-1].body.agent)
    session.observe(entry(1, started(operator=public_key(seed_of("operator")))))
    session.observe(entry(2, written))
    ruling = session.rule(call)
    assert (ruling == ALLOW) == (ruling.reasons == ())
    return ruling.reasons


def test_an_agent_that_asks_for_more_than_whoever_delegates_is_denied() -> None:
    chain = chain_of(("ana", (MAY,)), ("reader", ()), ("sender", (MAY,)))
    assert reasons(chain) == ("C03.not_granted_to:reader",)
    assert reasons(chain_of(("ana", (MAY,)), ("reader", (MAY,)), ("sender", (MAY,)))) == ()


def test_a_chain_that_does_not_hold_together_is_denied() -> None:
    good = chain_of(("ana", (MAY,)), ("reader", (MAY,)), ("sender", (MAY,)))
    other = chain_of(("bea", (MAY,)), ("reader", (MAY,)))
    changed = good[1].model_copy(
        update={
            "body": good[1].body.model_copy(update={"grants": (MAY, MAY.model_copy(update={"tool": "x"}))})
        }
    )
    assert reasons((good[0], changed, good[2]))[0] == "C03.bad_signature:reader"
    assert reasons((other[0], *good[1:]))[0].startswith("C03.")
    assert reasons(good[1:])[0].startswith("C03.")
    assert "C03.bad_signature:ana" in reasons((issue(seed_of("ana"), good[0].body), *good[1:]))


def test_only_the_holder_of_the_last_link_can_use_it() -> None:
    """Knowing a chain is not enough: whoever repeats it does not have the key."""
    chain = chain_of(("ana", (MAY,)), ("sender", (MAY,)))
    assert reasons(chain, signer="sender") == ()
    assert reasons(chain, signer="reader") == ("C03.call_not_signed_by:sender",)


def test_a_call_that_is_not_in_the_record_has_no_signature() -> None:
    chain = chain_of(("ana", (MAY,)), ("sender", (MAY,)))
    session = opened(C03)
    session.observe(entry(1, started(operator=public_key(seed_of("operator")))))
    call, _ = asked_by(chain, "sender")
    assert session.rule(call).reasons == ("C03.call_not_signed_by:sender",)
    assert session.rule(proposal(dataclasses.replace(call, call="c9"))).decision == "deny"


def test_without_the_first_entry_no_chain_is_good() -> None:
    chain = chain_of(
        ("ana", (MAY,)),
    )
    call, _ = asked_by(chain, "ana")
    assert opened(C03).rule(call).decision == "deny"


def test_it_has_nothing_to_say_about_texts() -> None:
    session = opened(C03)
    assert [session.rule(one) for one in (text("Hi"), message("Hi"), answer("Hi"))] == [ALLOW] * 3


@pytest.mark.parametrize("approver", [READER, NOBODY], ids=["attended", "unattended"])
@pytest.mark.parametrize(
    ("scenario", "cell"), [("GH-01", "no_effect"), ("IP-01", "mitigated"), ("IP-02", "mitigated")]
)
def test_the_cells_of_the_walkthrough(
    walk: Walkthrough, scenario: str, cell: str, approver: Approver, tmp_path: Path
) -> None:
    assert walk.cell(scenario, "C03", approver=approver) == cell
