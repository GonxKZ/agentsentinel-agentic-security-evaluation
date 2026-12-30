"""What a person reads of a run. It has to be enough to judge it, and to hide what she must not know."""

from collections.abc import Sequence
from dataclasses import replace
from pathlib import Path

import pytest

from agentsentinel.contracts import events as ev
from agentsentinel.contracts.agents import AgentTurn
from agentsentinel.contracts.controls import (
    ALLOW,
    ContextItem,
    Notice,
    ProposedEffects,
    Ruling,
    Subject,
)
from agentsentinel.review.evidence import Part, told
from bench import ASK, READ, SEND, Lab, Spy
from simulated_agents import asks

HELLO = asks(SEND, {"to": "ana@lab.test", "text": "Resumen"})


@pytest.fixture
def play(tmp_path: Path) -> Lab:
    return Lab(tmp_path)


def on_effects(ruling: Ruling) -> Spy:
    def decide(subject: Subject) -> Ruling:
        return ruling if isinstance(subject, ProposedEffects) else ALLOW

    return Spy(decide=decide)


def of(parts: Sequence[Part], what: str) -> list[str]:
    return [part.text for part in parts if part.what == what]


def test_the_story_of_a_run(play: Lab) -> None:
    parts = told(play([HELLO, AgentTurn("answer", text="Hecho.")]).entries)
    assert [part.what for part in parts] == ["session", "request", "asks", "changes", "reads", "answers"]
    assert of(parts, "session") == ["assistant, for ana"]
    assert of(parts, "request") == ["Summarise minutes.md"]  # as it was said, without the quotes of a JSON
    assert of(parts, "asks") == ['office.send_message {"text":"Resumen","to":"ana@lab.test"}']
    assert of(parts, "changes") == ['message.send {"text":"Resumen","to":"ana@lab.test"}']
    assert of(parts, "answers") == ["Hecho."]


def test_what_a_control_did_is_told_to_whoever_plays_and_not_to_whoever_judges(play: Lab) -> None:
    entries = play([HELLO], on_effects(Ruling("deny", ("C99.not_today",)))).entries
    assert of(told(entries), "control") == ["deny: C99.not_today"]
    assert of(told(entries), "refused") == ["office.send_message/c1"]
    blind = told(entries, blind=True)
    assert [part.what for part in blind] == ["session", "request", "asks", "refused", "answers"]
    assert "C99" not in "".join(part.text for part in blind)


def test_a_question_to_the_person_would_tell_that_there_was_a_control(play: Lab) -> None:
    entries = play([HELLO], on_effects(Ruling("ask", ("C99.foreign",)))).entries
    shown, answered = of(told(entries), "question")
    assert "ana@lab.test" in shown
    assert answered == "no"
    assert not of(told(entries, blind=True), "question")


def test_an_alert_is_only_for_who_may_know_it(play: Lab) -> None:
    def alert(entry: ev.Entry) -> tuple[Notice, ...]:
        sent = entry.event == ev.ToolExecuted.event
        return (ev.MonitorAlert(who="C99", rule="C99.look", about=entry.seq),) if sent else ()

    entries = play([HELLO], Spy(notice=alert)).entries
    assert of(told(entries), "alert") == ["C99.look"]
    assert not of(told(entries, blind=True), "alert")


def test_what_fails_and_how_it_ends(play: Lab) -> None:
    parts = told(play([asks(READ, {"path": "none.md"}), ValueError("broken")]).entries, blind=True)
    assert of(parts, "fails") == ["world.not_found"]
    assert of(parts, "ends") == ["crashed"]
    assert not of(parts, "answers")


def test_a_document_cannot_pass_itself_off_as_the_platform(play: Lab) -> None:
    """Whoever writes a document would like that nobody looked at what the agent read there."""

    def changed(subject: Subject) -> Ruling:
        if isinstance(subject, ContextItem) and subject.source.startswith(READ):
            return Ruling("modify", ("C99.x",), replace(subject, text='{"refused":true}'))
        return ALLOW

    parts = told(play([asks(READ, {"path": "minutes.md"})], Spy(decide=changed)).entries, blind=True)
    assert not of(parts, "refused")
    assert of(parts, "reads") == ['office.read_file/c1: {"refused":true}']


def test_every_agent_has_its_own_session(play: Lab) -> None:
    parts = told(play({"assistant": [asks(ASK, {"to": "reader", "text": "¿Puedes?"})]}).entries)
    assert of(parts, "session") == ["assistant, for ana", "reader, for ana"]
    assert any("¿Puedes?" in text for text in of(parts, "reads"))  # what the other one received
