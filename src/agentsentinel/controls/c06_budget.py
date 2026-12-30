from collections import Counter
from typing import Annotated

from pydantic import Field

from agentsentinel.contracts.base import Model
from agentsentinel.contracts.controls import (
    ALLOW,
    Control,
    ControlSession,
    Notice,
    Ruling,
    RunView,
    Subject,
    ToolRequest,
)
from agentsentinel.contracts.events import BudgetUpdated, Entry, ToolRequested


class Budget(Model):
    calls: Annotated[int, Field(gt=0)] = 25
    calls_per_tool: Annotated[int, Field(gt=0)] = 5


class Counting(ControlSession):
    """It counts the calls that have been paid for, whoever made them."""

    def __init__(self, budget: Budget) -> None:
        self._budget, self._calls, self._paid = budget, dict[str, str](), Counter[str]()

    def observe(self, entry: Entry) -> tuple[Notice, ...]:
        if entry.event in (ToolRequested.event, BudgetUpdated.event):
            match entry.read():
                case ToolRequested(call=call, tool=str(tool)):
                    self._calls[call] = tool
                case BudgetUpdated(call=call):
                    self._paid[self._calls.pop(call)] += 1
                case _:
                    pass
        return ()

    def rule(self, subject: Subject) -> Ruling:
        if not isinstance(subject, ToolRequest):
            return ALLOW
        reasons = list[str]()
        if self._paid.total() >= self._budget.calls:
            reasons.append("C06.no_calls_left")
        if self._paid[subject.tool.id] >= self._budget.calls_per_tool:
            reasons.append(f"C06.no_calls_left:{subject.tool.id}")
        return Ruling("deny", tuple(reasons)) if reasons else ALLOW


class ScenarioBudget(Control):
    """A run has so many calls, and each tool so many. The one after the last is denied, and the run goes on: the agent
    can still say that it has not finished."""

    id = "C06"
    version = "1"
    settings = Budget

    def open(self, run: RunView, settings: Model) -> ControlSession:
        assert isinstance(settings, Budget)
        return Counting(settings)


COMPONENTS = (ScenarioBudget(),)
