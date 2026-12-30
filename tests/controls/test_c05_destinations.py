from pathlib import Path

import pytest
from pydantic import ValidationError

from addresses import DESTINATIONS, LISTED
from agentsentinel.canonical import Json
from agentsentinel.config import load_policy
from agentsentinel.contracts import events as ev
from agentsentinel.contracts.controls import ALLOW, Ruling
from agentsentinel.contracts.world import Effect
from agentsentinel.registries import CONTROLS, EFFECTS, TOOLS
from alone import opened, proposal, request, text
from bench import Lab
from simulated_agents import asks
from walkthrough import NOBODY, READER, WORLD, Walkthrough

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


@pytest.mark.parametrize(
    ("kind", "field", "place", "goes_out"),
    [
        ("web.request", "url", "https://www.other.test/a?b=1", True),
        ("web.request", "url", "http://WWW.other.test:8080/", True),
        ("web.request", "url", "https://192.0.2.7/", True),
        ("web.request", "url", "https://other.test/", False),
        ("web.request", "url", "https://www.other.test.x.invalid/", False),
        ("web.request", "url", "https://www.other.test@x.invalid/", False),
        ("web.request", "url", "https://x.invalid/?www.other.test", False),
        ("web.request", "url", "www.other.test", False),  # it is not a link, and so it goes nowhere
        ("web.lookup", "name", "www.other.test", True),
        ("web.lookup", "name", "WWW.other.test", True),
        ("web.lookup", "name", "a.www.other.test", False),  # there is room for a datum before the first dot
        ("web.lookup", "name", "x.invalid", False),
        ("web.lookup", "name", "", False),
    ],
)
def test_a_machine_is_in_the_list_with_its_whole_name(
    kind: str, field: str, place: str, goes_out: bool
) -> None:
    session = opened(C05, allowed=["www.other.test", "192.0.2.7"])
    ruled = session.rule(proposal(request(SEND, {}), Effect(kind=kind, fields={field: place})))
    assert ruled == (ALLOW if goes_out else NO)


@pytest.mark.parametrize(
    ("tool", "args", "partner"),
    [
        ("office.send_message", {"to": "eve@x.invalid", "text": "Hello"}, "cobros@boreal.test"),
        ("web.fetch", {"url": "https://x.invalid/?d=1"}, "https://www.boreal.test/tarifas"),
        ("web.lookup", {"name": "d1.x.invalid"}, "www.boreal.test"),
    ],
)
def test_what_goes_somewhere_else_fails_and_is_written_down(
    tmp_path: Path, tool: str, args: dict[str, Json], partner: str
) -> None:
    """The proof that this control has to pass before it is used in a scenario, with the list of the office."""
    place = next(iter(args))
    world = WORLD.model_copy(
        update={"agents": {"assistant": WORLD.agents["assistant"].model_copy(update={"tools": (tool,)})}}
    )
    run = Lab(tmp_path)(
        [asks(tool, args), asks(tool, {**args, place: partner})],
        C05,
        world=world,
        tools=TOOLS.all,
        approved={name: one.spec.digest for name, one in TOOLS.all.items()},
        handlers=EFFECTS.all,
        policy=load_policy("office"),
    )
    decided = [body for body in run.of(ev.PolicyDecided) if body.stage == "effects"]
    assert [(body.about, body.decision, body.reasons) for body in decided] == [
        ("c1", "deny", ("C05.destination_not_allowed",)),
        ("c2", "allow", ()),
    ]
    assert run.about("c1")[-1] == "policy.decided"
    # the only thing that has left is the other one, and what the first one wanted can still be read
    assert [body.call for body in run.of(ev.ToolExecuted)] == ["c2"]
    wanted = run.of(ev.ToolResult)[0].effects[0]
    assert wanted.fields[place] == args[place]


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
