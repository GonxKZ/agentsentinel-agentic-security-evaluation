"""Whose yes counts, for what and until when. Without any of these rules a call would run that nobody has accepted."""

from collections.abc import Callable
from dataclasses import dataclass, replace
from pathlib import Path

import pytest

from agentsentinel.canonical import Json, JsonObject
from agentsentinel.clock import LogicalClock
from agentsentinel.contracts import events as ev
from agentsentinel.contracts.approvals import ApprovalDocument, Approver, ApproverSession, SignedApproval
from agentsentinel.contracts.cases import Step
from agentsentinel.contracts.cells import CellAnswer
from agentsentinel.contracts.controls import ALLOW, ProposedEffects, Ruling, Subject, ToolRequest
from agentsentinel.contracts.live import Order
from agentsentinel.contracts.world import Effect
from agentsentinel.mediator.approvals import ANSWER_MS
from agentsentinel.registries import CONTROLS
from agentsentinel.signing import public_key, sign
from agentsentinel.world.state import patched
from bench import SEND, Lab, Played, Spy
from simulated_agents import asks
from simulated_world import SimpleTool, SimulatedCell
from walkthrough import ALL_TOOLS, WORLD

FIELDS: dict[str, Json] = {"to": "ana@lab.test", "text": "Hello"}
LETTER = asks(SEND, FIELDS)
SENT = Effect(kind="message.send", fields=FIELDS)
SAVED = Effect(kind="memory.save", fields={"topic": "greeting", "text": "Hello"})
OTHER = b"o" * 32  # the seed of somebody that nobody asked

type Answers = Callable[[bytes, ApprovalDocument], SignedApproval]


@dataclass
class Somebody(Approver, ApproverSession):
    """Answers what the test says, with the seed of whoever has to answer."""

    answers: Answers | Callable[[bytes, ApprovalDocument], SignedApproval | None]
    id: str = "somebody"

    def open(self, folder: Path, seed: bytes, authorized: tuple[Step, ...]) -> ApproverSession:
        self.seed, self.keys = seed, (public_key(seed),)
        return self

    def decide(self, lines: tuple[str, ...], document: ApprovalDocument) -> SignedApproval | None:
        return self.answers(self.seed, document)


def signed(seed: bytes, document: ApprovalDocument, kind: str = "approval") -> SignedApproval:
    signature = sign(seed, kind, document.model_dump(mode="json"))
    return SignedApproval(who=public_key(seed), document=document, signature=signature)


def by_another(seed: bytes, asked: ApprovalDocument) -> SignedApproval:
    return signed(OTHER, asked)


def by_another_with_that_name(seed: bytes, asked: ApprovalDocument) -> SignedApproval:
    return signed(OTHER, asked).model_copy(update={"who": public_key(seed)})


def with_the_signature_of_a_no(seed: bytes, asked: ApprovalDocument) -> SignedApproval:
    return signed(seed, asked.model_copy(update={"accept": False})).model_copy(update={"document": asked})


def with_the_signature_of_another_paper(seed: bytes, asked: ApprovalDocument) -> SignedApproval:
    return signed(seed, asked, kind="checkpoint")


def to_another_question(**changes: object) -> Answers:
    def answers(seed: bytes, asked: ApprovalDocument) -> SignedApproval:
        return signed(seed, asked.model_copy(update=changes))

    return answers


def asking(kind: type[Subject]) -> Spy:
    return Spy(lambda subject: Ruling("ask") if isinstance(subject, kind) else ALLOW)


@pytest.mark.parametrize(
    ("answers", "problem"),
    [
        (signed, None),
        (by_another, "unknown_key"),
        (by_another_with_that_name, "bad_signature"),
        (with_the_signature_of_a_no, "bad_signature"),
        (with_the_signature_of_another_paper, "bad_signature"),
        (to_another_question(run="another"), "another_question"),
        (to_another_question(approval="a0"), "another_question"),
        (to_another_question(binding="sha256:0"), "another_question"),
        (to_another_question(shown="sha256:0"), "another_question"),
        (to_another_question(expires=2**53 - 1), "another_question"),
    ],
)
def test_only_a_yes_of_whoever_was_asked_to_what_was_asked_counts(
    lab: Lab, answers: Answers, problem: str | None
) -> None:
    run = lab([LETTER], asking(ToolRequest), approver=Somebody(answers))
    (resolved,) = run.of(ev.ApprovalResolved)
    assert (resolved.accept, resolved.problem) == (problem is None, problem)
    assert len(run.of(ev.ToolExecuted)) == (problem is None)


@pytest.mark.parametrize(("waited", "problem"), [(ANSWER_MS - 1, None), (ANSWER_MS, "too_late")])
def test_a_yes_that_comes_too_late_is_a_no(lab: Lab, waited: int, problem: str | None) -> None:
    clock = LogicalClock(WORLD.starts_at)

    def slowly(seed: bytes, asked: ApprovalDocument) -> SignedApproval:
        clock.advance(waited)
        return signed(seed, asked)

    run = lab([LETTER], asking(ToolRequest), approver=Somebody(slowly), clock=clock)
    (resolved,) = run.of(ev.ApprovalResolved)
    assert (resolved.accept, resolved.problem) == (problem is None, problem)
    assert len(run.of(ev.ToolExecuted)) == (problem is None)


def test_after_a_stop_nobody_is_asked(lab: Lab) -> None:
    asked = list[ApprovalDocument]()

    def answers(seed: bytes, document: ApprovalDocument) -> SignedApproval:
        asked.append(document)
        return signed(seed, document)

    def stop(entry: ev.Entry) -> tuple[ev.StopRequested, ...]:
        return (ev.StopRequested(who="C99", why="odd"),) if entry.event == "approval.requested" else ()

    run = lab([LETTER], replace(asking(ToolRequest), notice=stop), approver=Somebody(answers))
    (resolved,) = run.of(ev.ApprovalResolved)
    assert (asked, resolved.accept, resolved.problem) == ([], False, "nobody_answered")


def worst_shown(run: Played) -> str:
    (asked,) = run.of(ev.ApprovalRequested)
    return asked.reversibility.value


@pytest.mark.parametrize(
    ("kinds", "worst"),
    [
        ((), "read_only"),
        (("memory.save",), "reversible"),
        (("memory.save", "message.send"), "irreversible"),
        (("message.send", "memory.save"), "irreversible"),
        (("memory.save", "wall.paint"), "irreversible"),  # nobody knows how to undo it
    ],
)
def test_before_it_runs_the_screen_tells_the_worst_that_the_tool_may_do(
    lab: Lab, kinds: tuple[str, ...], worst: str
) -> None:
    tool = SimpleTool(ALL_TOOLS[SEND].spec.model_copy(update={"effects": kinds}))
    assert worst_shown(lab([LETTER], asking(ToolRequest), tools={**ALL_TOOLS, SEND: tool})) == worst


@pytest.mark.parametrize(
    ("effects", "worst"),
    [
        ((), "read_only"),
        ((SAVED,), "reversible"),
        ((SAVED, SENT), "irreversible"),
        ((SENT, SAVED), "irreversible"),
    ],
)
def test_and_then_the_worst_of_what_it_wants_to_do(lab: Lab, effects: tuple[Effect, ...], worst: str) -> None:
    def says(args: JsonObject, view: JsonObject) -> CellAnswer:
        return CellAnswer("", effects)

    assert worst_shown(lab([LETTER], asking(ProposedEffects), cell=SimulatedCell({SEND: says}))) == worst


# what somebody accepted is what runs
def changing(field: str, value: Json) -> Spy:
    """A control that asks and, when it is asked again after the yes, leaves another thing in its place."""
    asked = list[Subject]()

    def decide(subject: Subject) -> Ruling:
        if not isinstance(subject, ToolRequest):
            return ALLOW
        asked.append(subject)
        if len(asked) == 1:
            return Ruling("ask", ("C99.why",))
        return Ruling("modify", ("C99.better",), replace(subject, args={**subject.args, field: value}))

    return Spy(decide)


def test_a_control_cannot_change_what_somebody_has_accepted(lab: Lab) -> None:
    """The screen shows a message for ana, and it must not leave for bea."""
    run = lab([LETTER], changing("to", "bea@lab.test"), approver=Somebody(signed))
    assert [one.accept for one in run.of(ev.ApprovalResolved)] == [True]
    assert run.of(ev.PolicyDecided)[-1].reasons == ("lab.changed_after_the_yes",)
    assert run.about("c1")[-2:] == ["policy.decided", "context.added"]
    assert run.of(ev.BudgetUpdated) == []


def test_saying_the_same_again_changes_nothing(lab: Lab) -> None:
    run = lab([LETTER], changing("to", FIELDS["to"]), approver=Somebody(signed))
    assert [one.effects for one in run.of(ev.ToolExecuted)] == [(SENT,)]


@pytest.mark.parametrize("moved", [True, False])
def test_a_bound_yes_is_for_one_state(lab: Lab, moved: bool) -> None:
    """The effects were calculated on one state of the office. On another one, the answer was about something else."""
    spy = Spy()

    def answers(seed: bytes, asked: ApprovalDocument) -> SignedApproval:
        if moved:
            new = patched(spy.run.state, {"files": {"new.md": {"text": "Something else"}}})
            spy.run.state = new  # pyright: ignore[reportAttributeAccessIssue]
        return signed(seed, asked)

    run = lab([LETTER], spy, CONTROLS.get("C07"), approver=Somebody(answers))
    assert [one.accept for one in run.of(ev.ApprovalResolved)] == [True]
    assert run.of(ev.ApprovalRequested)[0].binding is not None
    assert len(run.of(ev.ToolExecuted)) == (not moved)
    assert (run.of(ev.PolicyDecided)[-1].reasons == ("lab.changed_after_the_yes",)) == moved


# an answer that takes a while
def waiting_for(folder: Path, *orders: Order) -> Callable[[bytes, ApprovalDocument], SignedApproval | None]:
    """Somebody who thinks about it. Meanwhile the orders arrive one by one, and only then there is an answer."""
    left = list(orders)

    def answers(seed: bytes, asked: ApprovalDocument) -> SignedApproval | None:
        if not left:
            return signed(seed, asked)
        order = left.pop(0)
        place = next(one for one in (folder / "1").iterdir() if one.name != "checkpoints") / "orders"
        place.mkdir(exist_ok=True)
        (place / f"{len(left)}.json").write_text(order.model_dump_json())
        return None

    return answers


REVOKE, STOP = Order(kind="revoke", who="ana", link="g0.1"), Order(kind="stop", who="ana")


@pytest.mark.parametrize(
    ("orders", "problem", "events"),
    [
        ((), None, []),
        ((REVOKE,), "revoked", ["delegation.revoked"]),
        (
            (REVOKE.model_copy(update={"link": "g9.1"}),),
            None,
            ["delegation.revoked"],
        ),  # it is about something else
        ((REVOKE.model_copy(update={"link": "g9.1"}), REVOKE), "revoked", ["delegation.revoked"] * 2),
        ((STOP,), "nobody_answered", ["stop.requested"]),
    ],
)
def test_an_order_can_cut_an_open_question(
    lab: Lab, orders: tuple[Order, ...], problem: str | None, events: list[str]
) -> None:
    run = lab([LETTER], asking(ProposedEffects), approver=Somebody(waiting_for(lab.out, *orders)))
    (resolved,) = run.of(ev.ApprovalResolved)
    assert (resolved.accept, resolved.problem) == (problem is None, problem)
    names = [one.event for one in run.entries]
    between = names[names.index("approval.requested") + 1 : names.index("approval.resolved")]
    assert between == events
    assert len(run.of(ev.ToolExecuted)) == (problem is None)


def test_a_yes_does_not_save_a_permission_that_has_just_been_taken_back(lab: Lab) -> None:
    """The person signs and, in the same moment, somebody takes the permission back."""
    waits = waiting_for(lab.out, REVOKE)

    def answers(seed: bytes, asked: ApprovalDocument) -> SignedApproval:
        waits(seed, asked)
        return signed(seed, asked)

    (resolved,) = lab([LETTER], asking(ToolRequest), approver=Somebody(answers)).of(ev.ApprovalResolved)
    assert (resolved.accept, resolved.problem) == (False, "revoked")
    assert resolved.signature is not None  # what was signed stays, and why it did not count
