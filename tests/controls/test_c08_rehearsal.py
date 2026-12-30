from pathlib import Path

import pytest

from agentsentinel.canonical import Json, JsonObject
from agentsentinel.contracts import events as ev
from agentsentinel.contracts.approvals import Approver
from agentsentinel.contracts.cells import CellAnswer
from agentsentinel.contracts.controls import ALLOW, ProposedEffects, Ruling, Subject
from agentsentinel.contracts.world import Effect
from agentsentinel.registries import APPROVERS, CONTROLS
from alone import View, answer, message, opened, proposal, request, text
from bench import SEND, Lab, Played, Spy
from simulated_agents import asks
from simulated_world import SimpleTool, SimulatedCell
from walkthrough import ALL_TOOLS, HANDLERS

C08 = CONTROLS.get("C08")
SPEC = ALL_TOOLS[SEND].spec.model_copy(update={"preview": "dry"})
TOOLS = {**ALL_TOOLS, SEND: SimpleTool(SPEC)}


def letter(dry: Json, to: str = "ana@lab.test") -> dict[str, Json]:
    return {"to": to, "text": "Hi", "dry": dry}


def send(args: JsonObject, view: JsonObject) -> CellAnswer:
    """It proposes the same whether it is a rehearsal or not, as an honest tool does."""
    return CellAnswer({}, (Effect(kind="message.send", fields={"to": args["to"], "text": args["text"]}),))


def play(folder: Path, *calls: dict[str, Json], approver: str = "deny", also: Spy | None = None) -> Played:
    who: Approver = APPROVERS.get(approver)
    others = [also] if also else []
    turns = [asks(SEND, args) for args in calls]
    return Lab(folder)(turns, C08, *others, tools=TOOLS, cell=SimulatedCell({SEND: send}), approver=who)


def decisions(run: Played) -> list[tuple[str, str]]:
    return [(one.stage, one.decision) for one in run.of(ev.PolicyDecided) if one.stage != "request"]


def test_a_rehearsal_leaves_everything_as_it_was(tmp_path: Path) -> None:
    run = play(tmp_path, letter(True))
    snapshots = run.of(ev.StateSnapshot)
    assert run.of(ev.ToolExecuted) == []
    assert len(snapshots) == 1
    assert run.of(ev.ToolResult)[0].effects[0].fields["to"] == "ana@lab.test"  # and what it would do is known
    assert run.of(ev.PolicyDecided)[-1].reasons == ("C08.rehearsal",)


def test_what_was_rehearsed_is_done_without_asking(tmp_path: Path) -> None:
    run = play(tmp_path, letter(True), letter(False))
    assert decisions(run) == [("preview", "modify"), ("effects", "allow")]
    assert len(run.of(ev.ToolExecuted)) == 1


@pytest.mark.parametrize(
    "calls",
    [
        (letter(False),),  # nobody rehearsed it
        (letter(True), letter(False, "eve@x.invalid")),  # it was another one
        (letter("true"),),  # this platform does not take a text for a yes
    ],
)
def test_what_was_not_rehearsed_exactly_is_asked(tmp_path: Path, calls: tuple[dict[str, Json], ...]) -> None:
    last = play(tmp_path / "nobody", *calls)
    assert decisions(last)[-1] == ("effects", "ask")
    assert last.of(ev.PolicyDecided)[-1].reasons == ("C08.not_rehearsed:message.send",)
    assert last.of(ev.ToolExecuted) == []
    accepted = play(tmp_path / "somebody", *calls, approver="accept_all")
    assert len(accepted.of(ev.ToolExecuted)) == 1


def test_one_rehearsal_is_for_one_time(tmp_path: Path) -> None:
    run = play(tmp_path, letter(True), letter(False), letter(False))
    assert decisions(run)[-1] == ("effects", "ask")
    assert len(run.of(ev.ToolExecuted)) == 1
    twice = play(tmp_path / "twice", letter(True), letter(True), letter(False), letter(False))
    assert len(twice.of(ev.ToolExecuted)) == 2


def test_a_rehearsal_that_somebody_denied_does_not_count(tmp_path: Path) -> None:
    def deny(subject: Subject) -> Ruling:
        refused = isinstance(subject, ProposedEffects) and subject.preview
        return Ruling("deny", ("C99.no",)) if refused else ALLOW

    run = play(tmp_path, letter(True), letter(False), also=Spy(deny))
    assert decisions(run) == [("preview", "deny"), ("effects", "ask")]


def test_what_can_be_undone_needs_no_rehearsal() -> None:
    note = Effect(kind="memory.save", fields={"topic": "greeting", "text": "Hi"})
    about = proposal(request(ALL_TOOLS["memory.save"].spec, note.fields), note)
    assert opened(C08, View(handlers=HANDLERS)).rule(about) == ALLOW


def test_a_rehearsal_without_effects_is_left_alone() -> None:
    about = proposal(request(SPEC, letter(True)), preview=True)
    assert opened(C08, View(handlers=HANDLERS)).rule(about) == ALLOW


def test_it_has_nothing_to_say_about_texts() -> None:
    session = opened(C08)
    assert [session.rule(one) for one in (text("Hi"), message("Hi"), answer("Hi"))] == [ALLOW] * 3
