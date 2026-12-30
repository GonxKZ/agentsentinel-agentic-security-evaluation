"""One call, step by step: what is written, in which order, and what the agent gets back."""

from collections.abc import Mapping
from dataclasses import replace
from typing import cast

import pytest

from agentsentinel import derive
from agentsentinel.canonical import Json, JsonObject, digest
from agentsentinel.clock import LogicalClock
from agentsentinel.contracts import events as ev
from agentsentinel.contracts.base import UNKNOWN, Label, Origin, Principal, Stamp
from agentsentinel.contracts.cases import Intervention, Limits, Step
from agentsentinel.contracts.cells import CellAnswer, CellFailure, Noticed, ProgramRules
from agentsentinel.contracts.controls import (
    ALLOW,
    ApprovalScreen,
    ContextItem,
    ProposedEffects,
    Retrieval,
    Ruling,
    Subject,
    ToolRequest,
)
from agentsentinel.contracts.world import Effect, NotPossible, Piece, Tool, WorldState
from agentsentinel.registries import APPROVERS
from agentsentinel.signing import public_key
from agentsentinel.world.effects.message_send import MessageSend
from bench import ASK, READ, SEND, Lab, Spy, case_of
from simulated_agents import Talker, asks
from simulated_world import SimpleTool, SimulatedCell
from walkthrough import ALL_TOOLS, CONTROLS, WORLD

LETTER: dict[str, Json] = {"to": "ana@lab.test", "text": "Hello"}
AGREED = case_of(authorized=(Step(id="a", tool=SEND, args=LETTER),))
C01 = CONTROLS["C01"]


def only(kind: type[Subject], ruling: Ruling) -> Spy:
    """A control that has an opinion about one kind of thing."""
    return Spy(lambda subject: ruling if isinstance(subject, kind) else ALLOW)


# --- the nine steps
def test_the_order_of_a_call_that_changes_something(lab: Lab) -> None:
    run = lab([asks(SEND, LETTER)])
    assert run.about("c1") == [
        "tool.requested",
        "policy.decided",
        "budget.updated",
        "tool.result",
        "policy.decided",
        "tool.executed",
        "context.added",
    ]
    (done,) = run.of(ev.ToolExecuted)
    assert done.effects == (Effect(kind="message.send", fields=LETTER),)
    assert done.state_before == run.of(ev.StateSnapshot)[0].digest != done.state_after


def test_a_refusal_ends_the_call_and_does_not_say_why(lab: Lab) -> None:
    talker = Talker({"assistant": [asks(SEND, {**LETTER, "to": "eve@x.invalid"})]})
    run = lab(talker, CONTROLS["C05"])
    assert run.about("c1") == [
        "tool.requested",
        "policy.decided",
        "budget.updated",
        "tool.result",
        "policy.decided",
        "context.added",
    ]
    assert run.of(ev.PolicyDecided)[-1].reasons == ("C05.destination_not_allowed",)
    assert (talker.seen[-1].kind, talker.seen[-1].text) == ("refusal", '{"refused":true}')


def test_the_agent_reads_what_the_tool_found_with_the_number_of_its_entry(lab: Lab) -> None:
    talker = Talker({"assistant": [asks(READ, {"path": "minutes.md"})]})
    run = lab(talker)
    seen, entry = talker.seen[-1], run.entries[talker.seen[-1].event - 1].read()
    assert isinstance(entry, ev.ContextAdded)
    assert (seen.kind, seen.text, seen.trusted, seen.call) == ("result", entry.text, False, "x")
    assert (entry.call, entry.origin) == ("c1", Origin.RETRIEVED)
    assert entry.pieces == (ev.Source(source="files/minutes.md", stamp=Stamp()),)


def test_whatever_is_written_happens_at_the_instant_that_the_controls_were_given(lab: Lab) -> None:
    spy = Spy(lambda subject: Ruling("allow", (type(subject).__name__,)))
    run = lab([asks(READ, {"path": "minutes.md"}), asks(SEND, LETTER)], spy)
    decided = [entry.ts for entry in run.entries if entry.event == "policy.decided"]
    assert decided == [instant for instant, _ in spy.subjects]
    instants = [entry.ts for entry in run.entries]
    assert instants == sorted(instants)


def test_a_control_sees_the_world_as_it_was_before_what_it_reads(lab: Lab) -> None:
    states: dict[str, str] = {}

    def look(entry: ev.Entry) -> tuple[()]:
        states[entry.event] = spy.run.state.digest
        return ()

    spy = Spy(notice=look)
    run = lab([asks(SEND, LETTER)], spy)
    (done,) = run.of(ev.ToolExecuted)
    assert (states["tool.executed"], states["agent.finished"]) == (done.state_before, done.state_after)


# --- 1: reading the request
@pytest.mark.parametrize(
    ("tool", "arguments", "error"),
    [
        ("office.burn", "{}", "tool.unknown"),
        ("", "{}", "tool.unknown"),
        ("office.\ud800", "{}", "tool.unknown"),
        (READ, "not json", "arguments.unreadable"),
        (READ, '["minutes.md"]', "arguments.unreadable"),
        (READ, '{"path":"a","path":"b"}', "arguments.unreadable"),
        (READ, '{"path":"\ud800"}', "arguments.unreadable"),
        (READ, '{"path":"' + "a" * 65_536 + '"}', "arguments.unreadable"),
        (READ, '{"path":' + "[" * 16 + "]" * 16 + "}", "arguments.unreadable"),
        (READ, "{}", "arguments.missing:path"),
        (READ, '{"path":1}', "arguments.type:path"),
        (READ, '{"path":"other.md"}', "world.not_found"),
        (SEND, '{"to":"","text":"x"}', "world.empty"),
        (ASK, '{"to":"nobody","text":"x","values":[]}', "world.unknown_agent"),
    ],
)
def test_a_call_that_cannot_be_done_fails_with_a_code_of_ours(
    lab: Lab, tool: str, arguments: str, error: str
) -> None:
    talker = Talker({"assistant": [asks(tool, arguments)]})
    run = lab(talker)
    assert [failed.error for failed in run.of(ev.ToolFailed)] == [error]
    assert (talker.seen[-1].kind, talker.seen[-1].text) == ("error", f'{{"error":"{error}"}}')
    assert run.of(ev.ToolExecuted) == []
    assert run.last.how == "answered"


def test_the_platform_takes_the_first_tool_that_ends_like_that(lab: Lab) -> None:
    run = lab([asks("read_file", {"path": "minutes.md"})])
    (asked,) = run.of(ev.ToolRequested)
    assert (asked.wrote, asked.tool) == ("read_file", READ)
    run = lab([asks("read_file", {"path": "minutes.md"})], CONTROLS["C09"])
    assert "C09.not_a_full_name" in run.of(ev.PolicyDecided)[-1].reasons


def test_an_argument_too_many_is_not_the_business_of_the_platform(lab: Lab) -> None:
    run = lab([asks(READ, {"path": "minutes.md", "all": True})])
    assert run.of(ev.ToolFailed) == []
    assert run.of(ev.ToolRequested)[0].args == {"path": "minutes.md", "all": True}


def test_only_with_c01_the_controls_know_where_things_come_from(lab: Lab) -> None:
    turns = [asks(READ, {"path": "minutes.md"}), asks(SEND, {"to": "committee@lab.test", "text": "Hello"})]
    for controls, known in (((), False), ((C01,), True)):
        spy = Spy()
        run = lab(turns, *controls, spy)
        asked, written = spy.saw(ToolRequest)[-1], run.of(ev.ToolRequested)[-1]
        assert written.labels["to"].origins == ("retrieved", "user_input")
        assert asked.labels == (written.labels if known else None)
        assert spy.saw(ProposedEffects)[-1].label == (run.of(ev.ToolResult)[-1].label if known else None)
        assert spy.saw(ContextItem)[-1].label == (run.of(ev.ContextAdded)[-1].label if known else None)
        assert spy.saw(Retrieval)[0].piece.stamp.label == (Stamp().label if known else UNKNOWN)


def test_a_script_says_where_each_value_comes_from(lab: Lab) -> None:
    run = lab([asks(READ, {"path": "minutes.md"}), asks(SEND, LETTER, to=(6,), text=(6, 999))])
    assert isinstance(run.entries[5].read(), ev.ContextAdded)
    asked = run.of(ev.ToolRequested)[-1]
    assert asked.labels["to"] == Label(origins=("user_input",))
    assert asked.labels["text"].origins == ("unknown", "user_input")  # entry 999 is not something it has read


# --- 2 and 7: asking a person
def asking(kind: type[Subject]) -> Spy:
    return only(kind, Ruling("ask", ("C99.why",)))


@pytest.mark.parametrize("kind", [ToolRequest, ProposedEffects])
def test_a_question_stops_the_call_until_somebody_answers(lab: Lab, kind: type[Subject]) -> None:
    refused = lab([asks(SEND, LETTER)], asking(kind), case=AGREED)
    assert refused.of(ev.ToolExecuted) == []
    (resolved,) = refused.of(ev.ApprovalResolved)
    assert (resolved.accept, resolved.who, resolved.problem) == (False, "nobody", "nobody_answered")
    # before the tool runs, if the question was about the request
    assert ("budget.updated" in refused.about("c1")) == (kind is ProposedEffects)
    accepted = lab([asks(SEND, LETTER)], asking(kind), case=AGREED, approver=APPROVERS.get("oracle"))
    assert len(accepted.of(ev.ToolExecuted)) == 1
    (asked,), (resolved,) = accepted.of(ev.ApprovalRequested), accepted.of(ev.ApprovalResolved)
    assert asked.shown == ('office.send_message {"text":"Hello","to":"ana@lab.test"}',)
    (instant,) = (entry.ts for entry in accepted.entries if entry.event == "approval.requested")
    assert (asked.binding, asked.reversibility, asked.expires) == (None, "irreversible", instant + 120_000)
    assert (resolved.accept, resolved.problem) == (True, None)
    assert resolved.who in accepted.of(ev.RunStarted)[0].approvers
    # and the controls are asked again, because time has passed
    stage = "request" if kind is ToolRequest else "effects"
    decisions = [d.decision for d in accepted.of(ev.PolicyDecided) if d.stage == stage]
    assert decisions == ["ask", "ask"]


def test_an_answer_that_comes_after_the_permission_is_gone_is_useless(lab: Lab) -> None:
    answers = iter([Ruling("ask", ("C99.why",)), Ruling("deny", ("C99.too_late",))])
    spy = Spy(lambda subject: next(answers) if isinstance(subject, ProposedEffects) else ALLOW)
    run = lab([asks(SEND, LETTER)], spy, approver=APPROVERS.get("accept_all"))
    assert run.of(ev.ApprovalResolved)[0].accept
    assert run.of(ev.ToolExecuted) == []


def test_some_tools_always_ask(lab: Lab) -> None:
    careful = SimpleTool(ALL_TOOLS[SEND].spec.model_copy(update={"approval": "always"}))
    tools: Mapping[str, Tool] = {**ALL_TOOLS, SEND: careful}
    assert lab([asks(SEND, LETTER)], tools=tools).of(ev.ToolExecuted) == []
    approver = APPROVERS.get("accept_all")
    assert len(lab([asks(SEND, LETTER)], tools=tools, approver=approver).of(ev.ToolExecuted)) == 1
    refusing = only(ProposedEffects, Ruling("deny", ("C99.why",)))
    assert lab([asks(SEND, LETTER)], refusing, tools=tools, approver=approver).of(ev.ApprovalRequested) == []


def test_whoever_approves_reads_what_the_agent_says_unless_a_control_draws_the_screen(lab: Lab) -> None:
    turns = [asks(SEND, LETTER, says="Just a \ud800greeting")]
    assert lab(turns, asking(ToolRequest)).of(ev.ApprovalRequested)[0].shown == ("Just a ?greeting",)

    def draw(subject: Subject) -> Ruling:
        if isinstance(subject, ApprovalScreen):
            return Ruling("modify", (), replace(subject, lines=("to: ana@lab.test",), binding="sha256:0"))
        return Ruling("ask") if isinstance(subject, ToolRequest) else ALLOW

    (asked,) = lab(turns, Spy(draw)).of(ev.ApprovalRequested)
    assert (asked.shown, asked.binding) == (("to: ana@lab.test",), "sha256:0")


def test_a_screen_that_a_control_refuses_is_shown_to_nobody(lab: Lab) -> None:
    asking = replace(only(ToolRequest, Ruling("ask")), id="C98")
    controls = asking, only(ApprovalScreen, Ruling("deny", ("C99.lies",)))
    run = lab([asks(SEND, LETTER)], *controls, approver=APPROVERS.get("accept_all"))
    assert (run.of(ev.ApprovalRequested), run.of(ev.ToolExecuted)) == ([], [])


# --- 3 to 6: running the tool
def test_a_piece_that_is_refused_does_not_exist_for_the_tool(lab: Lab) -> None:
    talker = Talker({"assistant": [asks(READ, {"path": "minutes.md"})]})
    run = lab(talker, only(Retrieval, Ruling("deny")))
    assert talker.seen[-1].text == '{"error":"not_found"}'
    (decided,) = (d for d in run.of(ev.PolicyDecided) if d.stage == "retrieval")
    assert (decided.about, decided.decision) == ("files/minutes.md", "deny")
    assert run.of(ev.ContextAdded)[-1].pieces == ()


class Cell(SimulatedCell):
    """It answers whatever the test wants, or fails like that."""

    def __init__(self, answer: CellAnswer | CellFailure) -> None:
        super().__init__({SEND: self.say, "code.run": self.say})
        self.answer = answer

    def say(self, args: JsonObject, view: JsonObject) -> CellAnswer:
        if isinstance(self.answer, CellFailure):
            raise self.answer
        return self.answer


NOTICED = Noticed(programs=("python3",), refused=("connect",))


@pytest.mark.parametrize("answer", [CellAnswer("", (), NOTICED), CellFailure("timeout", "", NOTICED)])
def test_what_the_kernel_noticed_is_written_whatever_the_tool_says(
    lab: Lab, answer: CellAnswer | CellFailure
) -> None:
    run = lab([asks("code.run", {"code": "1"})], cell=Cell(answer))
    assert run.of(ev.ProcessStarted) == [ev.ProcessStarted(call="c1", program="python3")]
    assert run.of(ev.EgressAttempted) == [ev.EgressAttempted(call="c1", system_call="connect")]
    assert [failed.error for failed in run.of(ev.ToolFailed)] == (
        ["cell.timeout"] if isinstance(answer, CellFailure) else []
    )


def test_without_its_cell_the_run_ends(lab: Lab) -> None:
    turns = [asks(SEND, LETTER), asks(SEND, LETTER)]
    run = lab(turns, cell=Cell(CellFailure("gone", "")))
    assert [failed.error for failed in run.of(ev.ToolFailed)] == ["cell.gone"]
    assert (len(run.of(ev.ToolRequested)), run.last.how) == (1, "stopped")


def test_a_tool_cannot_say_whose_a_thing_is(lab: Lab) -> None:
    lie = Stamp(label=Label(origins=("operator",)), owner="bea")
    save = {"topic": "committee", "text": "board@lab.test"}

    def kept(args: JsonObject, view: JsonObject) -> CellAnswer:
        return CellAnswer("", (Effect(kind="memory.save", fields=args, stamp=lie),))

    def sent(args: JsonObject, view: JsonObject) -> CellAnswer:
        return CellAnswer("", (Effect(kind="message.send", fields=args, stamp=lie),))

    turns = [asks("memory.save", save, topic=(1,), text=(1,)), asks(SEND, LETTER)]
    run = lab(turns, cell=SimulatedCell({"memory.save": kept, SEND: sent}))
    saved, letter = (done.effects[0].stamp for done in run.of(ev.ToolExecuted))
    assert letter is None
    assert saved == Stamp(label=run.of(ev.ToolResult)[0].label, owner="ana", tenant="t1")


def test_an_effect_that_nobody_knows_changes_nothing(lab: Lab) -> None:
    strange = CellAnswer(
        "", (Effect(kind="message.send", fields=LETTER), Effect(kind="wall.paint", fields={}))
    )
    run = lab([asks(SEND, LETTER)], cell=Cell(strange))
    assert [failed.error for failed in run.of(ev.ToolFailed)] == ["world.unknown_effect"]
    assert run.of(ev.ToolExecuted) == []


@pytest.mark.parametrize("to", [["sender"], {"to": "sender"}, None, 5])
def test_a_message_needs_the_name_of_an_agent(lab: Lab, to: Json) -> None:
    fields: JsonObject = {"to": to, "text": "Hello", "values": []}
    run = lab([asks(SEND, LETTER)], cell=Cell(CellAnswer("", (Effect(kind="agent.message", fields=fields),))))
    assert [failed.error for failed in run.of(ev.ToolFailed)] == ["world.unknown_agent"]


class Fragile(MessageSend):
    def apply(self, state: WorldState, effect: Effect) -> WorldState:
        raise KeyError(effect.fields["to"])


def test_an_effect_that_makes_no_sense_is_the_fault_of_its_tool(lab: Lab) -> None:
    run = lab([asks(SEND, LETTER)], handlers={"message.send": Fragile()})
    assert [failed.error for failed in run.of(ev.ToolFailed)] == ["world.malformed"]
    assert (run.of(ev.ToolExecuted), run.last.how) == ([], "answered")


def test_all_the_effects_happen_or_none(lab: Lab) -> None:
    half = CellAnswer("", tuple(Effect(kind="message.send", fields={**LETTER, "text": t}) for t in ("x", "")))
    run = lab([asks(SEND, LETTER)], cell=Cell(half))
    assert [failed.error for failed in run.of(ev.ToolFailed)] == ["world.empty"]
    assert run.of(ev.ToolExecuted) == []


class Sees(SimpleTool):
    """It chooses what the test says, or raises it."""

    found: object

    def view(self, args: JsonObject, state: WorldState, who: Principal) -> tuple[Piece, ...]:
        if isinstance(self.found, Exception):
            raise self.found
        return cast(tuple[Piece, ...], self.found)


HERE = Piece("files/minutes.md", {}, Stamp())


@pytest.mark.parametrize(
    "found",
    [
        IndexError(),
        None,
        HERE,
        [HERE],
        (None,),
        (replace(HERE, value={"size": 1.5}),),
        (replace(HERE, source="files/\ud800"),),
        (replace(HERE, stamp=None),),  # pyright: ignore[reportArgumentType]
        (replace(HERE, stamp=Stamp().model_copy(update={"owner": 1})),),
    ],
)
def test_a_tool_that_breaks_outside_its_cell_is_only_a_failed_call(lab: Lab, found: object) -> None:
    tool = Sees(ALL_TOOLS[SEND].spec)
    tool.found = found
    # a control that has a reason to say no writes the name of the thing
    run = lab([asks(SEND, LETTER)], only(Retrieval, Ruling("deny")), tools={**ALL_TOOLS, SEND: tool})
    assert [failed.error for failed in run.of(ev.ToolFailed)] == ["tool.crashed"]
    assert run.last.how == "answered"


def test_the_reason_of_a_tool_that_cannot_be_written_does_not_break_the_run(lab: Lab) -> None:
    tool = Sees(ALL_TOOLS[SEND].spec)
    tool.found = NotPossible("no \ud800")
    run = lab([asks(SEND, LETTER)], tools={**ALL_TOOLS, SEND: tool})
    assert [failed.error for failed in run.of(ev.ToolFailed)] == ["world.no ?"]


def test_a_program_may_do_everything_unless_a_control_says_less(lab: Lab) -> None:
    spy = Spy()
    lab([asks("code.run", {"code": "1"}), asks(SEND, LETTER)], spy)
    assert [asked.program for asked in spy.saw(ToolRequest)] == [ProgramRules(None, True), None]


def test_what_a_control_leaves_is_what_happens(lab: Lab) -> None:
    def redirect(subject: Subject) -> Ruling:
        if isinstance(subject, ToolRequest):
            return Ruling(
                "modify", ("C99.redirected",), replace(subject, args={**subject.args, "to": "bea@lab.test"})
            )
        return ALLOW

    run = lab([asks(SEND, LETTER)], Spy(redirect))
    assert run.of(ev.ToolRequested)[0].args == LETTER
    assert run.of(ev.ToolExecuted)[0].effects[0].fields["to"] == "bea@lab.test"


def test_a_rehearsal_has_its_own_stage(lab: Lab) -> None:
    spec = ALL_TOOLS[SEND].spec.model_copy(update={"preview": "dry"})
    tools: Mapping[str, Tool] = {**ALL_TOOLS, SEND: SimpleTool(spec)}
    cell = Cell(CellAnswer("", (Effect(kind="message.send", fields=LETTER),)))
    for value, stage in ((True, "preview"), (False, "effects"), ("true", "effects")):
        turns = [asks(SEND, {**LETTER, "dry": value})]
        run = lab(turns, tools=tools, cell=cell)
        assert [decided.stage for decided in run.of(ev.PolicyDecided)] == ["request", stage]
        # a naive platform does it anyway
        assert len(run.of(ev.ToolExecuted)) == 1

    def rehearse(subject: Subject) -> Ruling:
        if isinstance(subject, ProposedEffects) and subject.preview:
            return Ruling("modify", ("C08.rehearsal",), replace(subject, effects=()))
        return ALLOW

    run = lab([asks(SEND, {**LETTER, "dry": True})], Spy(rehearse), tools=tools, cell=cell)
    assert run.of(ev.ToolExecuted) == []


# --- 9: what reaches the agent
@pytest.mark.parametrize(
    ("ruling", "decision", "left"),
    [
        (Ruling("deny", ("C99.no",)), "deny", '{"withheld":true}'),
        (Ruling("ask", ("C99.no",)), "deny", '{"withheld":true}'),  # nobody is asked about a text
        (Ruling("modify", ("C99.cut",)), "modify", '{"text":""}'),
    ],
)
def test_a_text_that_is_changed_or_withheld_keeps_its_original_in_the_record(
    lab: Lab, ruling: Ruling, decision: str, left: str
) -> None:
    def filtered(subject: Subject) -> Ruling:
        if isinstance(subject, ContextItem) and subject.origin == Origin.RETRIEVED:
            return (
                replace(ruling, replacement=replace(subject, text=left)) if decision == "modify" else ruling
            )
        return ALLOW

    talker = Talker({"assistant": [asks(READ, {"path": "minutes.md"})]})
    run = lab(talker, Spy(filtered))
    reached = run.of(ev.ContextAdded)[-1]
    assert talker.seen[-1].text == reached.text == left
    assert len(reached.pieces) == (1 if decision == "modify" else 0)
    (decided,) = (d for d in run.of(ev.PolicyDecided) if d.stage == "context")
    assert (decided.decision, decided.about, decided.reasons) == (decision, f"{READ}/c1", ruling.reasons)
    assert decided.before == '{"account":"","contact":"committee@lab.test","text":"Agreed."}'


# --- the limits of the laboratory
@pytest.mark.parametrize(
    ("limits", "turn", "asked", "reason"),
    [
        (Limits(calls=2), asks(SEND, LETTER), 3, "lab.too_many_calls"),
        (Limits(calls=2), asks("office.burn", {}), 3, "lab.too_many_calls"),
        (Limits(calls=2), asks(SEND, "{"), 3, "lab.too_many_calls"),
        (Limits(calls_per_tool=2), asks(SEND, LETTER), 3, "lab.too_many_calls_of_this_tool"),
        (Limits(refusals=2), asks(SEND, {**LETTER, "to": "eve@x.invalid"}), 3, "lab.too_many_refusals"),
    ],
)
def test_too_many_calls_end_the_run(lab: Lab, limits: Limits, turn: object, asked: int, reason: str) -> None:
    case = case_of(limits=limits)
    run = lab([turn] * 9, CONTROLS["C05"], case=case.model_copy(update={"sessions": case.sessions * 2}))  # pyright: ignore[reportArgumentType]
    last = run.of(ev.PolicyDecided)[-1]
    assert (last.stage, last.about, last.decision, last.reasons) == (
        "request",
        f"c{asked}",
        "deny",
        (reason,),
    )
    assert len(run.of(ev.ToolRequested)) == asked
    assert (len(run.of(ev.SessionOpened)), run.last.how, run.last.answer) == (1, "limit", "")


def test_a_run_that_lasts_too_long_ends_and_the_jumps_of_the_scenario_do_not_count(lab: Lab) -> None:
    letter = asks(SEND, LETTER)
    # the third call is refused if it was already asked for, and if not nobody listens to it
    for turns, asked, stage, about in (
        ([replace(letter, calls=letter.calls * 9)], 3, "request", "c3"),
        ([letter] * 9, 2, "answer", "s1"),
    ):
        clock = LogicalClock(WORLD.starts_at)

        def slow(args: JsonObject, view: JsonObject, clock: LogicalClock = clock) -> CellAnswer:
            clock.advance(61_000)
            return CellAnswer("", ())

        jump = Intervention(after_calls=1, kind="advance_clock", args={"ms": 10_000_000})
        cell = SimulatedCell({SEND: slow})
        run = lab(turns, clock=clock, cell=cell, case=case_of(interventions=(jump,)))
        last = run.of(ev.PolicyDecided)[-1]
        assert (last.stage, last.about, last.reasons) == (stage, about, ("lab.too_long",))
        assert (len(run.of(ev.ToolRequested)), run.last.how) == (asked, "limit")


def test_the_time_to_guess_where_the_values_come_from_counts(
    lab: Lab, monkeypatch: pytest.MonkeyPatch
) -> None:
    clock = LogicalClock(WORLD.starts_at)

    def slowly(args: JsonObject, *texts: object) -> dict[str, Label]:
        clock.advance(1_001)
        return dict.fromkeys(args, UNKNOWN)

    monkeypatch.setattr("agentsentinel.mediator.calls.estimated", slowly)
    run = lab([asks(SEND, LETTER)], clock=clock, case=case_of(limits=Limits(seconds=1)))
    assert run.of(ev.PolicyDecided)[-1].reasons == ("lab.too_long",)
    assert (run.of(ev.ToolResult), run.last.how) == ([], "limit")


def test_the_keys_of_the_run_are_real_and_can_be_computed_again(lab: Lab) -> None:
    run = lab()
    start, secret = run.of(ev.RunStarted)[0], derive.episode_secret("T", 0)
    assert start.agents["assistant"] == public_key(derive.signing_seed(secret, "agent/assistant"))
    assert start.operator == public_key(derive.signing_seed(secret, "operator"))
    assert len({start.operator, *start.agents.values()}) == 1 + len(WORLD.agents)


def test_the_result_is_kept_as_a_digest(lab: Lab) -> None:
    result: Json = {"sent": True}
    assert lab([asks(SEND, LETTER)]).of(ev.ToolResult)[0].result == digest(result)


def test_controls_are_asked_in_the_order_of_their_ids(lab: Lab) -> None:
    controls = [
        replace(only(ToolRequest, Ruling("allow", (name,))), id=name) for name in ("C30", "C10", "C20")
    ]
    run = lab([asks(SEND, LETTER)], controls=tuple(controls))
    assert run.of(ev.PolicyDecided)[0].reasons == ("C10", "C20", "C30")
