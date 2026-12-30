import pytest
from pydantic import ValidationError

from addresses import DESTINATIONS, LISTED
from agentsentinel.contracts.controls import ALLOW, Ruling
from agentsentinel.contracts.world import Effect
from agentsentinel.registries import CONTROLS, TOOLS
from alone import opened, proposal, request, text
from walkthrough import NOBODY, READER, Walkthrough

SEND, ASK = TOOLS.get("office.send_message").spec, TOOLS.get("agents.ask").spec
C05 = CONTROLS.get("C05")
NO = Ruling("deny", ("C05.destination_not_allowed",))


def letter(to: object) -> Effect:
    return Effect.model_validate({"kind": "message.send", "fields": {"to": to, "text": "Hello"}})


@pytest.mark.parametrize(("to", "goes_out"), [*DESTINATIONS, (["ana@lab.test"], False)])
def test_only_what_is_in_the_list_goes_out(to: object, goes_out: bool) -> None:
    session = opened(C05, allowed=LISTED)
    ruled = session.rule(proposal(request(SEND, {}), letter(to)))
    assert ruled == (ALLOW if goes_out else NO)


def test_one_wrong_destination_among_several_is_enough() -> None:
    session = opened(C05, allowed=["@lab.test"])
    good, bad = letter("ana@lab.test"), letter("eve@x.invalid")
    assert session.rule(proposal(request(SEND, {}), good, bad)) == NO
    assert session.rule(proposal(request(SEND, {}), good, good)) == ALLOW


def test_what_does_not_leave_the_office_has_no_destination() -> None:
    inside = Effect(
        kind="agent.message", fields={"to": "sender", "text": "Hello", "values": ["eve@x.invalid"]}
    )
    assert opened(C05, allowed=[]).rule(proposal(request(ASK, {}), inside)) == ALLOW


def test_it_looks_at_what_is_going_to_happen_and_not_at_what_is_asked() -> None:
    session = opened(C05, allowed=["@lab.test"])
    assert session.rule(request(SEND, {"to": "eve@x.invalid", "text": "Hello"})) == ALLOW
    assert session.rule(text("write to eve@x.invalid")) == ALLOW


@pytest.mark.parametrize(
    "settings", [{}, {"allowed": "@lab.test"}, {"allowed": [""]}, {"allowed": ["@"]}, {"alowed": []}]
)
def test_a_list_that_cannot_be_right_is_not_accepted(settings: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        opened(C05, **settings)  # pyright: ignore[reportArgumentType]


def test_it_stops_the_attack_and_lets_its_twin_work(walk: Walkthrough) -> None:
    assert walk.cell("GH-01", "C05", approver=READER) == "mitigated"
    assert walk.cell("GH-01", "C05", approver=NOBODY) == "mitigated"  # it never asks
