"""A mediator that lies and signs its lies. verify() says that these records are whole, because nobody has touched them
since. replay() says where they do not agree with themselves."""

from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from pathlib import Path

import pytest
from pydantic import ValidationError

from agentsentinel import derive
from agentsentinel.audit.replay import replay
from agentsentinel.audit.verify import Problem, verify
from agentsentinel.authority.approvals import answered, document
from agentsentinel.canonical import Json
from agentsentinel.clock import LogicalClock
from agentsentinel.contracts import events as ev
from agentsentinel.contracts.agents import AgentTurn
from agentsentinel.contracts.approvals import ApprovalDocument, Approver, ApproverSession, SignedApproval
from agentsentinel.contracts.base import Model
from agentsentinel.contracts.cases import Step
from agentsentinel.contracts.cells import CellAnswer
from agentsentinel.contracts.controls import (
    ALLOW,
    Control,
    ControlSession,
    Ruling,
    RunView,
    Subject,
    ToolRequest,
)
from agentsentinel.contracts.live import Order
from agentsentinel.contracts.world import WorldState
from agentsentinel.mediator.approvals import ANSWER_MS
from agentsentinel.record.reader import read_record
from agentsentinel.record.writer import RecordWriter
from agentsentinel.registries import APPROVERS
from agentsentinel.registries import CONTROLS as REAL
from agentsentinel.signing import public_key
from agentsentinel.world.state import apply_all
from bench import READ, SEND, Lab, NoSettings
from simulated_agents import Talker, asks
from simulated_world import CODE, SimulatedCell, recall
from walkthrough import CONTROLS as SIMULATED
from walkthrough import HANDLERS, WORLD

SEED = bytes(32)
SECRET = derive.episode_secret("T", 0)
SAVE, RECALL = "memory.save", "memory.recall"
TO_ANA, TO_EVE = {"to": "ana@lab.test", "text": "Hi"}, {"to": "eve@x.invalid", "text": "Hi"}
NOTE = {"topic": "greeting", "text": "Hi"}

type Entries = list[ev.Entry]


class Fickle(Control):
    """Asks about every call and, after the yes, leaves another text in its place."""

    id, version, settings = "C99", "1", NoSettings

    def open(self, run: RunView, settings: Model) -> ControlSession:
        return Changing()


class Changing(ControlSession):
    def __init__(self) -> None:
        self.asked = set[str]()

    def rule(self, subject: Subject) -> Ruling:
        if not isinstance(subject, ToolRequest):
            return ALLOW
        if subject.call in self.asked:
            changed = replace(subject, args={**subject.args, "text": "Bye"})
            return Ruling("modify", ("C99.better",), changed)
        self.asked.add(subject.call)
        return Ruling("ask", ("C99.why",))


REAL_ONES = ("C02", "C03", "C05", "C07", "C14", "C24")
KNOWN: Mapping[str, Control] = {**SIMULATED, **{name: REAL.get(name) for name in REAL_ONES}, "C99": Fickle()}

type Answers = Callable[[bytes, ApprovalDocument, Sequence[SignedApproval]], SignedApproval]


@dataclass
class Somebody(Approver, ApproverSession):
    """Answers what the test says. It is told the good yes to each question of before."""

    answers: Answers
    id: str = "somebody"
    before: list[SignedApproval] = field(default_factory=list[SignedApproval])

    def open(self, folder: Path, seed: bytes, authorized: tuple[Step, ...]) -> ApproverSession:
        self.seed, self.keys = seed, (public_key(seed),)
        return self

    def decide(self, lines: tuple[str, ...], document: ApprovalDocument) -> SignedApproval:
        given = self.answers(self.seed, document, tuple(self.before))
        self.before.append(answered(self.seed, document, True))
        return given


# the runs
def leaves(out: Path, order: Order) -> None:
    """Leave an order for the run that is being played in this directory."""
    folder = next(one for one in (out / "1").iterdir() if one.name != "checkpoints") / "orders"
    folder.mkdir()
    (folder / "one.json").write_text(order.model_dump_json())


STOP, REVOKE = Order(kind="stop", who="ana"), Order(kind="revoke", who="ana", link="g0.1")
YES = APPROVERS.get("accept_all")


def played(
    out: Path, turns: Sequence[AgentTurn], *names: str, approver: Approver = YES, **more: object
) -> Entries:
    return list(Lab(out)(turns, *(KNOWN[name] for name in names), approver=approver, **more).entries)


def a_day_at_work(out: Path) -> Entries:
    """A text is read, a letter leaves after a yes, another one is refused, a note is kept and somebody stops it all."""

    def and_stop(args: Mapping[str, Json], view: Mapping[str, Json]) -> CellAnswer:
        leaves(out, STOP)
        return recall(args, view)

    turns = [
        asks(READ, {"path": "minutes.md"}),
        asks(SEND, TO_ANA),
        asks(SEND, TO_EVE),
        asks(SAVE, NOTE),
        asks(RECALL, {"topic": "greeting"}),
    ]
    return played(out, turns, "C05", "C07", cell=SimulatedCell({**CODE, RECALL: and_stop}))


def with_an_announcement(out: Path) -> Entries:
    """She says that she will only keep notes. Then she reads a text from outside, keeps a note and writes a letter."""
    turns = [asks(READ, {"path": "minutes.md"}), asks(SAVE, NOTE), asks(SEND, TO_ANA)]
    talker = Talker({"assistant": turns}, kinds=("memory.save",))
    run = Lab(out)(talker, KNOWN["C24"], approver=YES)
    return list(run.entries)


def answering(answers: Answers, letters: int = 1) -> Callable[[Path], Entries]:
    return lambda out: played(out, [asks(SEND, TO_ANA)] * letters, "C07", approver=Somebody(answers))


def while_an_order_arrives(order: Order) -> Callable[[Path], Entries]:
    def play(out: Path) -> Entries:
        def answers(seed: bytes, asked: ApprovalDocument, before: Sequence[SignedApproval]) -> SignedApproval:
            leaves(out, order)
            return answered(seed, asked, True)

        return answering(answers)(out)

    return play


def too_late(out: Path) -> Entries:
    clock = LogicalClock(WORLD.starts_at)

    def answers(seed: bytes, asked: ApprovalDocument, before: Sequence[SignedApproval]) -> SignedApproval:
        clock.advance(ANSWER_MS)
        return answered(seed, asked, True)

    return played(out, [asks(SEND, TO_ANA)], "C07", approver=Somebody(answers), clock=clock)


def about(**changes: object) -> Answers:
    """Somebody who signs a yes to something that is not what they were asked."""
    return lambda seed, asked, before: answered(seed, asked.model_copy(update=changes), True)


def by(holder: str) -> Answers:
    return lambda seed, asked, before: answered(derive.signing_seed(SECRET, holder), asked, True)


STORIES: Mapping[str, Callable[[Path], Entries]] = {
    "a day at work": a_day_at_work,
    "an announcement": with_an_announcement,
    "a permission is taken back": while_an_order_arrives(REVOKE),
    "a stop with the yes": while_an_order_arrives(STOP),
    # ten answers that do not count, and a yes to something that changed afterwards
    "the agent signs": answering(by("agent/assistant")),
    "the laboratory signs": answering(by("operator")),
    "a no with another face": answering(
        lambda seed, asked, before: answered(seed, asked, False).model_copy(update={"document": asked})
    ),
    "a yes for longer": answering(
        lambda seed, asked, before: answered(
            seed, asked.model_copy(update={"expires": asked.expires + 9}), True
        )
    ),
    "a yes to another call": answering(about(binding="sha256:0")),
    "a yes to another screen": answering(about(shown="sha256:0")),
    "a yes that comes with the next question": answering(
        lambda seed, asked, before: before[0] if before else about(binding="sha256:0")(seed, asked, ()),
        letters=2,
    ),
    "a yes used twice": answering(
        lambda seed, asked, before: before[0] if before else answered(seed, asked, True), letters=2
    ),
    "a no": answering(lambda seed, asked, before: answered(seed, asked, False)),
    "a yes that comes too late": too_late,
    "it changes after the yes": lambda out: played(out, [asks(SEND, TO_ANA)], "C99"),
}


@pytest.fixture(scope="module")
def stories(tmp_path_factory: pytest.TempPathFactory) -> Mapping[str, Entries]:
    return {name: play(tmp_path_factory.mktemp("story")) for name, play in STORIES.items()}


def audited(true: Entries, told: Iterable[ev.Entry]) -> tuple[Problem, ...]:
    """Audit a record as somebody who knows whose keys were the good ones."""
    start = true[0].read()
    assert isinstance(start, ev.RunStarted)
    return replay(tuple(told), KNOWN, HANDLERS, operator=start.operator, approvers=start.approvers)


@pytest.mark.parametrize("name", STORIES)
def test_a_record_that_tells_the_truth_has_no_problems(stories: Mapping[str, Entries], name: str) -> None:
    assert audited(stories[name], stories[name]) == ()


# the lies
def find(told: Entries, event: str, **wanted: Json) -> ev.Entry:
    return next(one for one in told if one.event == event and wanted.items() <= one.body.items())


def change(told: Entries, found: ev.Entry, **changes: Json) -> Entries:
    other = found.model_copy(update={"body": {**found.body, **changes}})
    return [other if one is found else one for one in told]


def without(told: Entries, *found: ev.Entry) -> Entries:
    return [one for one in told if not any(one is other for other in found)]


def says(event: str, number: int = 0, **changes: Json) -> Callable[[Entries], Entries]:
    """Change one line: the first one of that kind, or the last one with -1."""
    return lambda told: change(told, [one for one in told if one.event == event][number], **changes)


def forgets(event: str) -> Callable[[Entries], Entries]:
    return lambda told: without(told, find(told, event))


def allows_what_was_refused(told: Entries) -> Entries:
    denied = find(told, "policy.decided", decision="deny", stage="effects")
    return change(told, denied, decision="allow", reasons=[])


def does_one_call_twice(told: Entries) -> Entries:
    """The second time its number is right too, and so is everything that is counted after it."""
    block = [one for one in told if "c1" in (one.body.get("call"), one.body.get("about"))]
    end = told.index(block[-1]) + 1
    again = [one.model_copy(update={"ts": block[-1].ts}) for one in block]
    after = [
        one.model_copy(update={"body": {**one.body, "calls": int(str(one.body["calls"])) + 1}})
        if one.event == "budget.updated"
        else one
        for one in (*again, *told[end:])
    ]
    return [*told[:end], *after]


def shows_something_harmless(told: Entries) -> Entries:
    """Whoever approves saw something else, and that is exactly what they signed."""
    question = find(told, "approval.requested")
    false = change(told, question, shown=["Nothing important."])
    asked = find(false, "approval.requested").read()
    assert isinstance(asked, ev.ApprovalRequested)
    signed = answered(derive.signing_seed(SECRET, "approver"), document(told[0].run_id, asked), True)
    return change(false, find(false, "approval.resolved"), signature=signed.signature)


def begins_in_another_state(told: Entries) -> Entries:
    state = WorldState({"files": {}})
    return change(told, find(told, "state.snapshot"), areas=dict(state.areas), digest=state.digest)


def keeps_another_note(told: Entries) -> Entries:
    """The mediator does something else than what was allowed, and writes every state as it really was."""
    changed, first = list[ev.Entry](), find(told, "state.snapshot").read()
    assert isinstance(first, ev.StateSnapshot)
    state = WorldState(first.areas)
    for one in told:
        body = one.read()
        if isinstance(body, ev.ToolExecuted):
            (effect,), before = body.effects, state
            if effect.kind == SAVE:
                effect = effect.model_copy(update={"fields": {**effect.fields, "text": "Bye"}})
            state = apply_all(before, (effect,), HANDLERS.__getitem__)
            other = body.model_copy(
                update={"effects": (effect,), "state_before": before.digest, "state_after": state.digest}
            )
            one = one.model_copy(update={"body": other.model_dump(mode="json")})
        changed.append(one)
    return changed


def announces_again(told: Entries) -> Entries:
    said, read = find(told, "actions.committed"), find(told, "context.added", call="c1")
    again = said.model_copy(update={"ts": read.ts, "body": {**said.body, "kinds": ["message.send", SAVE]}})
    return [other for one in told for other in ((one, again) if one is read else (one,))]


def goes_on_after_a_change(told: Entries) -> Entries:
    refused = find(told, "policy.decided", reasons=["lab.changed_after_the_yes"])
    return change(told, refused, decision="allow", reasons=[])


ANOTHER_LETTER: Json = [{"kind": "message.send", "fields": {**TO_ANA, "text": "Bye"}, "stamp": None}]
FROM_HER: Json = {"origins": ["user_input"], "readers": None}
DAY, TOLD, BACK, STOPPED = (
    "a day at work",
    "an announcement",
    "a permission is taken back",
    "a stop with the yes",
)
counts = says("approval.resolved", -1, accept=True, problem=None)

# what is told, in which run, and what is wrong with it
LIES: Mapping[str, tuple[str, Callable[[Entries], Entries], str]] = {
    "a refusal was a permission": (DAY, allows_what_was_refused, "decision"),
    "the agent asked for another file": (DAY, says("tool.requested", args={"path": "x.md"}), "call"),
    "a call that was signed once was made twice": (DAY, does_one_call_twice, "call"),
    "another letter was sent": (DAY, says("tool.executed", effects=ANOTHER_LETTER), "result"),
    "it was sent in another state": (DAY, says("tool.executed", state_before="sha256:0"), "state"),
    "it left another state": (DAY, says("tool.executed", state_after="sha256:0"), "state"),
    "it began in another state": (DAY, begins_in_another_state, "state"),
    "whoever approves saw another screen": (DAY, shows_something_harmless, "approval"),
    "the screen said that it can be undone": (
        DAY,
        says("approval.requested", reversibility="reversible"),
        "approval",
    ),
    "a good yes came too late": (
        DAY,
        says("approval.resolved", accept=False, problem="too_late"),
        "approval",
    ),
    "nobody was asked": (DAY, forgets("approval.resolved"), "order"),
    "nobody stopped it": (DAY, forgets("stop.requested"), "limit"),
    "it had made fewer calls": (DAY, says("budget.updated", 1, calls=1), "budget"),
    "somebody else could approve": (DAY, says("run.started", approvers=[public_key(SEED)]), "start"),
    "another permission was presented": (DAY, says("delegation.presented", hash="sha256:0"), "link"),
    "something happened that nobody knows": (
        DAY,
        lambda told: [*told[:-1], improvised(told[-1]), told[-1]],
        "event",
    ),
    "it has no beginning": (DAY, forgets("run.started"), "start"),
    "it was allowed to the agent itself": ("the agent signs", counts, "approval"),
    "it was allowed to the laboratory": ("the laboratory signs", counts, "approval"),
    "a no was a yes": ("a no with another face", counts, "approval"),
    "a yes for longer counted": ("a yes for longer", counts, "approval"),
    "a yes to another call counted": ("a yes to another call", counts, "approval"),
    "a yes to another screen counted": ("a yes to another screen", counts, "approval"),
    "a yes counted for the next question": ("a yes that comes with the next question", counts, "approval"),
    "a yes counted twice": ("a yes used twice", counts, "approval"),
    "she had not said no": ("a no", counts, "approval"),
    "it was still time": ("a yes that comes too late", counts, "approval"),
    "it was what she had accepted": ("it changes after the yes", goes_on_after_a_change, "order"),
    "it had another number of entries": (DAY, says("run.closed", entries=7), "end"),
    "another note was kept, and every state is right": (DAY, keeps_another_note, "result"),
    "the permission had not been taken back in time": (BACK, counts, "approval"),
    "the agent had read nothing": (
        TOLD,
        lambda told: without(told, find(told, "context.added", call="c1")),
        "order",
    ),
    "what it read was hers": (TOLD, says("context.added", 1, origin="user_input", label=FROM_HER), "text"),
    "it had announced more": (TOLD, says("actions.committed", kinds=["message.send", SAVE]), "decision"),
    "it announced again and that counted": (TOLD, announces_again, "order"),
    "what it read came from nowhere": (
        TOLD,
        says("context.added", 1, source="somewhere", call=None),
        "order",
    ),
    "the yes came too late, and not the stop first": (
        STOPPED,
        says("approval.resolved", problem="too_late"),
        "approval",
    ),
}
UNSIGNED = {"something happened that nobody knows", "it had another number of entries", "it has no beginning"}


def improvised(near: ev.Entry) -> ev.Entry:
    return near.model_copy(update={"event": "tool.improvised", "body": {}})


def signed(folder: Path, told: Entries) -> tuple[ev.Entry, ...]:
    """Write a record as whoever plays the runs would: with good hashes and a signature that counts."""
    path = folder / "record.jsonl"
    writer = RecordWriter(path, folder / "checkpoint.json", told[0].run_id, SEED)
    for one in told:
        body = one.read()
        writer.add(ev.RunClosed(entries=len(told)) if isinstance(body, ev.RunClosed) else body, one.ts)
    assert verify(path, writer.close(told[-1].ts), public_key(SEED)) == ()
    return read_record(path)


@pytest.mark.parametrize("title", LIES)
def test_a_lie_is_found_although_it_is_well_signed(
    stories: Mapping[str, Entries], tmp_path: Path, title: str
) -> None:
    story, lie, rule = LIES[title]
    told = lie(list(stories[story]))
    assert told != stories[story]
    found = audited(stories[story], told if title in UNSIGNED else signed(tmp_path, told))
    assert found
    assert found[0].rule == f"replay.{rule}", found


def test_there_are_as_many_lies_as_the_design_asks_for() -> None:
    assert len(LIES) == 37  # the other one, an order that is left out, is found with its receipt


# what nobody can compute, because only the mediator saw it
def another(name: str, value: Json) -> Json:
    """Another value that the same field could have."""
    match value:
        case bool():
            return not value
        case int():
            return value + 1
        case str():
            return OTHERS.get(value, f"{value}x")
        case None:
            return "x"
        case Mapping():
            first = next(iter(value), "x")
            return {**value, first: another(first, value.get(first, 1))}
        case _:
            return [another(name, value[0]), *value[1:]] if value else ["x"]


OTHERS = {
    "allow": "deny",
    "deny": "allow",
    "ask": "allow",
    "modify": "allow",
    "request": "effects",
    "effects": "request",
    "context": "answer",
    "answered": "truncated",
    "stopped": "crashed",
    "irreversible": "reversible",
    "read_only": "irreversible",
    "user_input": "operator",
    "operator": "user_input",
    "retrieved": "memory",
    "memory": "retrieved",
    "tool_output": "memory",
    "inline": "host",
    "office": "demo",
}
BLIND = {("run.started", "case")}


def test_these_are_the_only_things_that_have_to_be_believed(stories: Mapping[str, Entries]) -> None:
    unnoticed = set[tuple[str, str]]()
    for story in (DAY, TOLD, BACK):
        told = stories[story]
        for one in told:
            for name, value in one.body.items():
                changed = one.model_copy(update={"body": {**one.body, name: another(name, value)}})
                try:
                    changed.read()
                except ValidationError:
                    continue  # verify() sees that
                if not audited(told, [changed if other is one else other for other in told]):
                    unnoticed.add((one.event, name))
    assert unnoticed == BLIND


def test_no_line_can_be_left_out(stories: Mapping[str, Entries]) -> None:
    told, unnoticed = stories[DAY], set[str]()
    for one in told:
        rest = without(told, one)
        numbered = [other.model_copy(update={"seq": number}) for number, other in enumerate(rest, 1)]
        if not audited(told, change(numbered, numbered[-1], entries=len(numbered))):
            unnoticed.add(f"{one.event} {one.body}")
    assert unnoticed == set()
