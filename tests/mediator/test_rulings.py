from collections.abc import Callable
from dataclasses import dataclass, replace

import pytest
from hypothesis import given
from hypothesis import strategies as st

from agentsentinel.contracts.base import Label, Origin, Principal, Stamp
from agentsentinel.contracts.cells import ProgramRules
from agentsentinel.contracts.controls import (
    ALLOW,
    Answer,
    ApprovalScreen,
    Caller,
    ContextItem,
    ControlSession,
    InboxMessage,
    Notice,
    ProposedEffects,
    Retrieval,
    Ruling,
    Subject,
    ToolOffer,
    ToolRequest,
)
from agentsentinel.contracts.events import Decision, Entry, Envelope, MonitorAlert, RunClosed
from agentsentinel.contracts.world import Effect, Piece, Reversibility, ToolSpec
from agentsentinel.mediator.rulings import Guard, combine
from agentsentinel.schema import arguments

ANA = Principal(id="ana", tenant="t1")
WHO = Caller(1, "assistant", ANA, (), ())
SPEC = ToolSpec(
    id="office.send_message", version="1", description="", parameters=arguments(to="string"), code_sha256="0"
)
REQUEST = ToolRequest(WHO, "c1", SPEC.id, SPEC, {"to": "ana@lab.test"}, None, None)
KEPT = Effect(kind="memory.save", fields={"text": "x"}, stamp=Stamp(owner="ana"))
EFFECTS = ProposedEffects(REQUEST, False, (KEPT,), None)
ENVELOPE = Envelope(run="r", message="m1", sender="a", recipient="b", number=1, expires=9, link="g", text="")
SUBJECTS: tuple[Subject, ...] = (
    ToolOffer(WHO, SPEC),
    ContextItem(WHO, "files/a", Origin.RETRIEVED, '{"text":"x"}', None),
    Retrieval(WHO, Piece("files/a", {}, Stamp())),
    REQUEST,
    EFFECTS,
    ApprovalScreen(REQUEST, ("a line",), None, Reversibility.IRREVERSIBLE),
    InboxMessage(WHO, ENVELOPE, None, None),
    Answer(WHO, "Done.", None, None),
)
ITEM = SUBJECTS[1]
LONG = "a" * 4_000_000  # with it no entry fits in the record
ORDER: tuple[Decision, ...] = ("allow", "modify", "ask", "deny")


@dataclass
class Says(ControlSession):
    decide: Callable[[Subject], Ruling]

    def rule(self, subject: Subject) -> Ruling:
        return self.decide(subject)


def guard(name: str, decide: Callable[[Subject], Ruling]) -> Guard:
    return Guard(name, Says(decide))


def changing(subject: Subject, other: Subject) -> tuple[Subject, Decision, tuple[str, ...]]:
    return combine([guard("C10", lambda _: Ruling("modify", ("C10.changed",), other))], subject)


# --- which answer wins
def about_letters(letter: str, decision: Decision) -> Callable[[Subject], Ruling]:
    """A control that minds one letter of a text. If it changes the text, it takes the letter away."""

    def decide(subject: Subject) -> Ruling:
        assert isinstance(subject, ContextItem)
        if letter not in subject.text or decision == "allow":
            return ALLOW
        changed = replace(subject, text=subject.text.replace(letter, "")) if decision == "modify" else None
        return Ruling(decision, (letter,), changed)

    return decide


ones = st.tuples(st.sampled_from("xyz"), st.sampled_from(ORDER))


@given(st.lists(ones, max_size=5), ones, st.integers(0, 5))
def test_one_more_control_never_turns_a_no_into_a_yes(
    ruled: list[tuple[str, Decision]], extra: tuple[str, Decision], position: int
) -> None:
    item = replace(ITEM, text='{"text":"xyz"}')
    guards = [guard(f"C{n}", about_letters(*one)) for n, one in enumerate(ruled)]
    _, before, _ = combine(guards, item)
    guards.insert(position, guard("new", about_letters(*extra)))
    changed, after, _ = combine(guards, item)
    if before == "deny":
        assert after != "allow"
        # only a control that changes what the others see can move them, and then the original does not go through
        assert after == "deny" or (extra[1] == "modify" and changed != item)
    if extra[1] != "modify":
        assert ORDER.index(after) >= ORDER.index(before)


def broken(subject: Subject) -> Ruling:
    raise ZeroDivisionError("a detail that nobody needs")


def confused(subject: Subject) -> Ruling:
    return Ruling("modify", ("C98.changed",), REQUEST)


@given(st.lists(ones, max_size=5), st.sampled_from([broken, confused]), st.integers(0, 5))
def test_one_that_fails_says_no_whatever_the_others_say(
    ruled: list[tuple[str, Decision]], failing: Callable[[Subject], Ruling], position: int
) -> None:
    guards = [guard(f"C{n}", about_letters(*one)) for n, one in enumerate(ruled)]
    guards.insert(position, guard("C98", failing))
    _, decision, reasons = combine(guards, replace(ITEM, text='{"text":"xyz"}'))
    assert decision == "deny"
    assert sum(reason.startswith("C98.failed:") for reason in reasons) == 1


def test_every_reason_is_kept_and_each_control_sees_what_the_previous_one_left() -> None:
    subject, decision, reasons = combine(
        [
            guard("C1", about_letters("x", "deny")),
            guard("C2", about_letters("y", "modify")),
            guard("C3", about_letters("y", "deny")),
            guard("C4", about_letters("z", "deny")),
        ],
        replace(ITEM, text='{"text":"xyz"}'),
    )
    assert isinstance(subject, ContextItem)
    assert (subject.text, decision, reasons) == ('{"text":"xz"}', "deny", ("x", "y", "z"))


@pytest.mark.parametrize("subject", SUBJECTS)
def test_a_question_only_makes_sense_about_something_that_can_wait(subject: Subject) -> None:
    _, decision, reasons = combine([guard("C04", lambda _: Ruling("ask", ("C04.why",)))], subject)
    assert decision == ("ask" if isinstance(subject, ToolRequest | ProposedEffects) else "deny")
    assert reasons == ("C04.why",)


# --- what a control may change
@pytest.mark.parametrize("subject", SUBJECTS)
@pytest.mark.parametrize("other", [*SUBJECTS, None])
def test_a_replacement_of_another_type_is_a_denial(subject: Subject, other: Subject | None) -> None:
    if other is None or type(other) is not type(subject):
        ruled = combine([guard("C10", lambda _: Ruling("modify", ("C10.changed",), other))], subject)
        assert ruled == (subject, "deny", ("C10.failed:replacement",))


def stamped(**changes: object) -> ProposedEffects:
    assert KEPT.stamp
    held = KEPT.model_copy(update={"stamp": KEPT.stamp.model_copy(update=changes)})
    return replace(EFFECTS, effects=(held,))


def running(programs: tuple[str, ...] | None, keeps_files: bool) -> ToolRequest:
    return replace(REQUEST, program=ProgramRules(programs, keeps_files))


SCREEN = SUBJECTS[5]
BOUND = replace(SCREEN, lines=("another",), binding="sha256:0")
OPEN, NARROW = running(None, True), running(("python3", "sh"), False)
HELD = stamped(quarantined=True, expires_at=5)
GOOD: list[tuple[Subject, Subject]] = [
    (ITEM, replace(ITEM, text='{"removed":true}')),
    (SUBJECTS[7], replace(SUBJECTS[7], text="Done. [not checked]")),
    (OPEN, replace(OPEN, args={"to": "x"}, program=ProgramRules(("python3",), False))),
    (OPEN, running(None, False)),
    (NARROW, running(("sh",), False)),
    (SCREEN, BOUND),
    (BOUND, BOUND),
    (EFFECTS, stamped(quarantined=True)),
    (EFFECTS, stamped(expires_at=5)),
    (stamped(expires_at=5), HELD),  # what another control had set stays as it was
    (HELD, stamped(quarantined=True, expires_at=4)),
    (replace(EFFECTS, preview=True), replace(EFFECTS, preview=True, effects=())),
]
BAD: list[tuple[Subject, Subject]] = [
    (ITEM, replace(ITEM, text="not json")),
    (ITEM, replace(ITEM, text='"\ud800"')),
    (ITEM, replace(ITEM, text='{"removed":true}', label=Label(origins=("operator",)))),
    (SUBJECTS[7], replace(SUBJECTS[7], who=replace(WHO, agent="other"))),
    (REQUEST, replace(REQUEST, tool=SPEC.model_copy(update={"effects": ()}), wrote="x")),
    (REQUEST, replace(REQUEST, args={})),  # the tool could not run
    (REQUEST, replace(REQUEST, args={"to": 5})),
    (SCREEN, replace(SCREEN, reversibility=Reversibility.READ_ONLY)),
    (EFFECTS, replace(EFFECTS, effects=())),
    (replace(EFFECTS, preview=True), replace(EFFECTS, effects=())),  # a rehearsal, emptied, is still one
    (EFFECTS, stamped(owner="bea")),
    (EFFECTS, replace(EFFECTS, effects=(KEPT.model_copy(update={"fields": {"text": "y"}}),))),
    (EFFECTS, replace(EFFECTS, effects=(KEPT.model_copy(update={"stamp": None}),))),
    (EFFECTS, replace(EFFECTS, effects=(KEPT, KEPT))),
    (SUBJECTS[0], replace(SUBJECTS[0], spec=SPEC.model_copy(update={"description": "x"}))),
    (SUBJECTS[2], replace(SUBJECTS[2], piece=Piece("files/a", {"text": "x"}, Stamp()))),
    (SUBJECTS[6], replace(SUBJECTS[6], signature="x")),
    # what another control held is not let go
    (HELD, stamped(expires_at=5)),
    (HELD, stamped(quarantined=True, expires_at=6)),
    (HELD, stamped(quarantined=True)),
    (NARROW, running(None, False)),
    (NARROW, running(("bash",), False)),
    (NARROW, running(("python3", "sh"), True)),
    (NARROW, REQUEST),
    (REQUEST, OPEN),  # a tool that starts no programs has no rules to give
    (BOUND, replace(BOUND, binding=None)),
    (BOUND, replace(BOUND, binding="sha256:1")),
    (BOUND, replace(BOUND, lines=("a line",))),  # it is what the binding is about
]


@pytest.mark.parametrize(("subject", "other"), GOOD)
def test_a_control_changes_what_it_may(subject: Subject, other: Subject) -> None:
    assert changing(subject, other) == (other, "modify", ("C10.changed",))


@pytest.mark.parametrize(("subject", "other"), BAD)
def test_and_nothing_else(subject: Subject, other: Subject) -> None:
    assert changing(subject, other) == (subject, "deny", ("C10.failed:replacement",))


@pytest.mark.parametrize(
    ("subject", "changes"),
    [
        (ITEM, {"text": 5}),
        (ITEM, {"text": f'"{LONG}"'}),
        (SUBJECTS[7], {"text": None}),
        (SUBJECTS[7], {"text": "\ud800"}),
        (REQUEST, {"args": ["to"]}),
        (REQUEST, {"args": {"to": "\ud800"}}),
        (REQUEST, {"args": {"to": 1.5}}),
        (OPEN, {"program": ProgramRules("python3", False)}),  # pyright: ignore[reportArgumentType]
        (OPEN, {"program": ProgramRules(("python3",), 0)}),  # pyright: ignore[reportArgumentType]
        (SCREEN, {"lines": "a line"}),
        (SCREEN, {"lines": ("\ud800",)}),
        (SCREEN, {"lines": (1,)}),
        (SCREEN, {"binding": 1}),
        (EFFECTS, {"effects": stamped(expires_at="tomorrow").effects}),
        (EFFECTS, {"effects": stamped(expires_at=10**20).effects}),
        (EFFECTS, {"effects": stamped(quarantined="yes").effects}),
        (EFFECTS, {"effects": [KEPT]}),
    ],
)
def test_what_it_leaves_has_to_be_of_its_type_and_fit_in_the_record(
    subject: Subject, changes: dict[str, object]
) -> None:
    left, decision, reasons = changing(subject, replace(subject, **changes))  # pyright: ignore[reportArgumentType]
    assert (left, decision, len(reasons)) == (subject, "deny", 1)
    assert reasons[0].startswith("C10.failed:")


PROGRAMS, INSTANTS, LINES, BINDINGS = ("python3", "sh"), range(5), ("a", "b"), (None, "x", "y")
TWO = replace(EFFECTS, effects=(KEPT, KEPT))


def lets(subject: Subject) -> set[object]:
    """All that can still happen: a program that starts, a file that stays, a thing that somebody reads at an instant,
    a screen that somebody signs."""
    match subject:
        case ToolRequest(program=ProgramRules(programs=some, keeps_files=files)):
            return {*(PROGRAMS if some is None else some), *(["files"] if files else [])}
        case ApprovalScreen(lines=lines, binding=binding):
            anything = {((line,), other) for line in LINES for other in BINDINGS}
            return {(lines, binding)} if binding else set[object](anything)
        case ProposedEffects(effects=effects):
            return {
                (number, now)
                for number, stamp in enumerate(effect.stamp or Stamp() for effect in effects)
                for now in INSTANTS
                if not stamp.quarantined and (stamp.expires_at is None or now < stamp.expires_at)
            }
        case _:
            raise AssertionError(subject)


def keeping(*kept: tuple[bool, int | None]) -> Subject:
    stamps = (Stamp(owner="ana", quarantined=quarantined, expires_at=when) for quarantined, when in kept)
    return replace(TWO, effects=tuple(KEPT.model_copy(update={"stamp": stamp}) for stamp in stamps))


def showing(line: str, binding: str | None) -> Subject:
    return replace(SCREEN, lines=(line,), binding=binding)


kept = st.tuples(st.booleans(), st.none() | st.sampled_from(INSTANTS))
proposals = st.builds(keeping, kept, kept)
requests = st.builds(running, st.none() | st.sampled_from([(), ("sh",), PROGRAMS]), st.booleans())
screens = st.builds(showing, st.sampled_from(LINES), st.sampled_from(BINDINGS))


@given(
    st.tuples(st.just(OPEN), requests, requests)
    | st.tuples(st.just(SCREEN), screens, screens)
    | st.tuples(st.just(TWO), proposals, proposals)
)
def test_whatever_a_control_leaves_nothing_that_another_held_is_let_go(
    subjects: tuple[Subject, Subject, Subject],
) -> None:
    subject, first, second = subjects
    held, left = (
        guard("C1", lambda _: Ruling("modify", (), first)),
        guard("C2", lambda _: Ruling("modify", (), second)),
    )
    assert combine([held], subject) == (first, "modify", ())
    final, decision, _ = combine([held, left], subject)
    assert lets(final) <= lets(first)
    assert (final, decision) in ((second, "modify"), (first, "deny"))


# --- a control that breaks
@pytest.mark.parametrize("subject", SUBJECTS)
def test_a_control_that_breaks_says_no(subject: Subject) -> None:
    assert combine([guard("C04", broken)], subject) == (subject, "deny", ("C04.failed:ZeroDivisionError",))


@pytest.mark.parametrize(
    "ruling",
    [
        None,
        "deny",
        Ruling("maybe"),  # pyright: ignore[reportArgumentType]
        Ruling("deny", None),  # pyright: ignore[reportArgumentType]
        Ruling("deny", "C04.no"),  # pyright: ignore[reportArgumentType]
        Ruling("deny", (4,)),  # pyright: ignore[reportArgumentType]
        Ruling("allow", ("C04.\ud800",)),
        Ruling("allow", (LONG,)),
    ],
)
def test_an_answer_that_is_not_one_is_a_control_that_breaks(ruling: Ruling) -> None:
    left, decision, reasons = combine([guard("C04", lambda _: ruling)], ITEM)
    assert (left, decision, len(reasons)) == (ITEM, "deny", 1)
    assert reasons[0].startswith("C04.failed:")


ENTRY = Entry(run_id="r", seq=1, ts=1, event="monitor.heartbeat", body={"about": 1}, prev_hash="")


ALERT = MonitorAlert(who="C06", rule="seen", about=1)


@pytest.mark.parametrize(
    "notices",
    [
        None,
        ALERT,
        [ALERT],
        (None,),
        (RunClosed(entries=1),),  # a control does not write the rest of the record
        (ALERT.model_copy(update={"about": "the first"}),),
        (ALERT.model_copy(update={"about": 10**20}),),
        (ALERT.model_copy(update={"rule": "\ud800"}),),
        (ALERT.model_copy(update={"rule": LONG}),),
    ],
)
def test_a_notice_that_is_not_one_is_a_control_that_has_lost_count(notices: tuple[Notice, ...]) -> None:
    class Notes(ControlSession):
        def observe(self, entry: Entry) -> tuple[Notice, ...]:
            return notices

    one = Guard("C06", Notes())
    assert one.observe(ENTRY) == ()
    assert (one.rule(REQUEST).decision, len(one.rule(REQUEST).reasons)) == ("deny", 1)


class Counts(ControlSession):
    def observe(self, entry: Entry) -> tuple[Notice, ...]:
        if entry.seq == 2:
            raise KeyError(entry.seq)
        return (MonitorAlert(who="C06", rule="seen", about=entry.seq),)


def test_a_control_that_loses_count_says_no_from_then_on() -> None:
    one = Guard("C06", Counts())
    assert one.observe(ENTRY) == (ALERT,)
    assert one.rule(REQUEST) == ALLOW
    assert one.observe(ENTRY.model_copy(update={"seq": 2})) == ()
    assert one.rule(REQUEST) == Ruling("deny", ("C06.failed:KeyError",))
    assert one.observe(ENTRY.model_copy(update={"seq": 3})) == ()
