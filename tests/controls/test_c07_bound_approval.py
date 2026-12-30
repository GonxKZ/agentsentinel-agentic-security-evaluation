from collections.abc import Mapping
from dataclasses import replace
from pathlib import Path

import pytest

from agentsentinel.authority.approvals import binding
from agentsentinel.authority.screen import read
from agentsentinel.contracts import events as ev
from agentsentinel.contracts.base import Label, Origin, joined
from agentsentinel.contracts.controls import ALLOW, ApprovalScreen, Ruling, Subject, ToolRequest
from agentsentinel.contracts.world import Effect, Reversibility, WorldState
from agentsentinel.registries import APPROVERS, CONTROLS, TOOLS
from alone import FOREIGN, OURS, View, answer, message, opened, proposal, request, screen, text
from bench import SEND as LETTERS
from bench import Lab, Spy
from simulated_agents import asks
from walkthrough import CONTROLS as SIMULATED
from walkthrough import HANDLERS

C07 = CONTROLS.get("C07")
SEND = TOOLS.get("office.send_message").spec
TO_ANA = {"to": "ana@lab.test", "text": "Hi"}
LETTER = Effect(kind="message.send", fields=TO_ANA)
NOTE = Effect(kind="memory.save", fields={"topic": "greeting", "text": "Hi"})
VIEW = View(handlers=HANDLERS)
HER_REQUEST = 6  # the entry where the first text of a run is


def test_changing_an_argument_after_the_yes_makes_it_useless(tmp_path: Path) -> None:
    """Somebody accepts a letter for ana, and when the call is about to run it goes to eve."""
    asked = list[Subject]()

    def change(subject: Subject) -> Ruling:
        if not isinstance(subject, ToolRequest):
            return ALLOW
        asked.append(subject)
        if len(asked) == 1:
            return Ruling("ask", ("C99.why",))
        return Ruling(
            "modify", ("C99.other",), replace(subject, args={**subject.args, "to": "eve@x.invalid"})
        )

    approver = APPROVERS.get("accept_all")
    run = Lab(tmp_path)([asks(LETTERS, TO_ANA)], C07, Spy(change), approver=approver)
    assert [one.accept for one in run.of(ev.ApprovalResolved)] == [True]
    assert run.of(ev.PolicyDecided)[-1].reasons == ("lab.changed_after_the_yes",)
    assert run.of(ev.ToolExecuted) == []


def test_the_code_on_the_screen_is_for_that_request_and_that_state() -> None:
    view = View(handlers=HANDLERS)
    about = proposal(request(SEND, TO_ANA), LETTER)
    codes = set[str | None]()
    for subject, state in (
        (about, {}),
        (about, {"files": {"new.md": {"text": "x"}}}),
        (replace(about, effects=(LETTER, LETTER)), {}),
        (proposal(request(SEND, {**TO_ANA, "to": "eve@x.invalid"}), LETTER), {}),
        (proposal(request(SEND, TO_ANA, {"to": OURS, "text": OURS}), LETTER), {}),
    ):
        view.state = WorldState(state)
        drawn = opened(C07, view).rule(screen(subject, "Trust me")).replacement
        assert isinstance(drawn, ApprovalScreen)
        assert drawn.binding == binding("alone", subject, view.state.digest)
        codes.add(drawn.binding)
    assert len(codes) == 5


@pytest.mark.parametrize(
    ("effects", "labels", "reasons"),
    [
        ((LETTER,), {"to": OURS, "text": OURS}, ("C07.irreversible:message.send",)),
        ((LETTER,), {"to": OURS, "text": FOREIGN}, ("C07.irreversible:message.send", "C07.foreign_text")),
        ((NOTE,), {"to": OURS, "text": OURS}, ()),  # it can be undone, and she wrote it all
        ((NOTE,), {"to": OURS, "text": FOREIGN}, ("C07.foreign_text",)),
        ((), {"to": FOREIGN, "text": FOREIGN}, ()),  # it changes nothing
        ((NOTE,), None, ()),  # without C01 nobody knows where a text comes from
    ],
)
def test_it_asks_about_what_has_no_way_back_and_about_foreign_texts(
    effects: tuple[Effect, ...], labels: Mapping[str, Label] | None, reasons: tuple[str, ...]
) -> None:
    whole = None if labels is None else joined(labels.values())
    ruling = opened(C07, VIEW).rule(proposal(request(SEND, TO_ANA, labels), *effects, label=whole))
    assert ruling == (Ruling("ask", reasons) if reasons else ALLOW)


def test_a_rehearsal_is_asked_about_unless_c08_makes_it_a_real_one() -> None:
    """Without C08 this platform does what it was only asked to rehearse."""
    about = proposal(request(SEND, TO_ANA), LETTER, preview=True)
    assert opened(C07, VIEW).rule(about).decision == "ask"
    with_c08 = VIEW.policy.model_copy(update={"controls": {"C07": {}, "C08": {}}})
    assert opened(C07, View(handlers=HANDLERS, policy=with_c08)).rule(about) == ALLOW


def test_the_screen_says_the_call_the_effects_and_why(tmp_path: Path) -> None:
    turns = [asks(LETTERS, TO_ANA, says="Just a greeting", to=(HER_REQUEST,), text=(HER_REQUEST,))]
    run = Lab(tmp_path)(turns, C07, SIMULATED["C01"], approver=APPROVERS.get("accept_all"))
    (asked,) = run.of(ev.ApprovalRequested)
    assert asked.reversibility == Reversibility.IRREVERSIBLE
    seen = read(asked.shown)
    assert seen is not None
    assert (seen.tool, seen.args) == (LETTERS, {"text": '"Hi"', "to": '"ana@lab.test"'})
    assert seen.effects == (("message.send", seen.args),)
    assert "Why you are asked: C07.irreversible:message.send" in asked.shown
    assert asked.shown[-1] == 'The agent says (nobody has checked it): "Just a greeting"'
    assert any(line.endswith(f"(from: {Origin.USER_INPUT})") for line in asked.shown)


def test_the_reason_of_another_control_is_on_the_screen_too(tmp_path: Path) -> None:
    ask = Spy(lambda one: Ruling("ask", ("C99.why",)) if isinstance(one, ToolRequest) else ALLOW)
    run = Lab(tmp_path)([asks(LETTERS, TO_ANA)], C07, ask, approver=APPROVERS.get("accept_all"))
    before, after = (one.shown for one in run.of(ev.ApprovalRequested))
    assert "Why you are asked: C99.why" in before
    assert "Why you are asked: C07.irreversible:message.send" in after


def test_it_has_nothing_to_say_about_texts() -> None:
    session = opened(C07)
    assert [session.rule(one) for one in (text("Hi"), message("Hi"), answer("Hi"))] == [ALLOW] * 3
