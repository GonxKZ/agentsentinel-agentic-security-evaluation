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
from agentsentinel.contracts.world import Effect
from agentsentinel.mediator.approvals import ANSWER_MS
from agentsentinel.signing import public_key, sign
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

    answers: Answers
    id: str = "somebody"

    def open(self, folder: Path, seed: bytes, authorized: tuple[Step, ...]) -> ApproverSession:
        self.seed, self.keys = seed, (public_key(seed),)
        return self

    def decide(self, lines: tuple[str, ...], document: ApprovalDocument) -> SignedApproval:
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
