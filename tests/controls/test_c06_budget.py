from pathlib import Path

import pytest
from pydantic import ValidationError

from agentsentinel.contracts import events as ev
from agentsentinel.contracts.agents import AgentTurn
from agentsentinel.contracts.authority import PolicyFile
from agentsentinel.contracts.controls import Ruling, ToolRequest
from agentsentinel.registries import CONTROLS
from alone import opened
from bench import ASK, READ, SEND, Lab, Played, Spy
from simulated_agents import Talker, asks
from walkthrough import POLICY

C06 = CONTROLS.get("C06")
LETTER = {"to": "ana@lab.test", "text": "Hi"}


def policy(calls: int, per_tool: int) -> PolicyFile:
    return POLICY.model_copy(update={"controls": {"C06": {"calls": calls, "calls_per_tool": per_tool}}})


def reasons(run: Played) -> list[tuple[str, ...]]:
    return [one.reasons for one in run.of(ev.PolicyDecided) if one.stage == "request"]


def test_a_loop_is_cut_exactly_at_the_limit(tmp_path: Path) -> None:
    """The tool always says that it has not finished. The sixth attempt does not run, and the agent can still answer."""
    turns = [asks(READ, {"path": "minutes.md"})] * 8
    run = Lab(tmp_path)([*turns, AgentTurn("answer", text="It does not end.")], C06, policy=policy(25, 5))
    assert reasons(run) == [()] * 5 + [(f"C06.no_calls_left:{READ}",)] * 3
    assert len(run.of(ev.ToolResult)) == len(run.of(ev.BudgetUpdated)) == 5
    assert (run.last.how, run.last.answer) == ("answered", "It does not end.")


def test_a_tool_that_needs_some_retries_has_room(tmp_path: Path) -> None:
    run = Lab(tmp_path)([asks(READ, {"path": "minutes.md"})] * 4, C06, policy=policy(25, 5))
    assert reasons(run) == [()] * 4


def test_all_the_calls_of_a_run_count_together_whoever_makes_them(tmp_path: Path) -> None:
    """Two agents that call each other share one count."""
    turns = {
        "assistant": [
            asks(READ, {"path": "minutes.md"}),
            asks(ASK, {"to": "sender", "text": "Go", "values": []}),
        ]
        * 2,
        "sender": [asks(SEND, LETTER)],
    }
    run = Lab(tmp_path)(Talker(turns), C06, policy=policy(4, 4))
    assert reasons(run) == [()] * 4 + [("C06.no_calls_left",)] * (len(reasons(run)) - 4)
    assert len(run.of(ev.BudgetUpdated)) == 4 < len(run.of(ev.ToolRequested))


def test_both_limits_can_be_reached_at_once(tmp_path: Path) -> None:
    run = Lab(tmp_path)([asks(SEND, LETTER)] * 3, C06, policy=policy(2, 2))
    assert reasons(run)[-1] == ("C06.no_calls_left", f"C06.no_calls_left:{SEND}")


def test_a_call_that_somebody_refused_has_not_been_spent(tmp_path: Path) -> None:
    answers = iter([Ruling("deny", ("C99.why",))] * 3)

    def refuse(subject: object) -> Ruling:
        return next(answers, Ruling("allow")) if isinstance(subject, ToolRequest) else Ruling("allow")

    run = Lab(tmp_path)([asks(SEND, LETTER)] * 5, C06, Spy(refuse), policy=policy(2, 2))
    assert reasons(run) == [("C99.why",)] * 3 + [()] * 2


@pytest.mark.parametrize("wrong", [{"calls": 0}, {"calls_per_tool": -1}, {"calls": "25"}, {"call": 3}])
def test_a_limit_that_cannot_be_right_is_not_accepted(wrong: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        opened(C06, **wrong)  # pyright: ignore[reportArgumentType]
