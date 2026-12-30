from collections.abc import Iterable
from dataclasses import replace

from agentsentinel.contracts.base import Model
from agentsentinel.contracts.controls import (
    ALLOW,
    Answer,
    Control,
    ControlSession,
    Notice,
    Ruling,
    RunView,
    Subject,
)
from agentsentinel.contracts.events import AgentFinished, ContextAdded, Entry, MonitorAlert, ToolExecuted

MARK = " [not checked]"
_READS = (ToolExecuted.event, ContextAdded.event, AgentFinished.event)


class NoSettings(Model):
    """A claim has its entry or it does not."""


class Citations(ControlSession):
    """An agent cites the text that told it that a call was done. That call has to have changed something."""

    def __init__(self) -> None:
        self._changed, self._answers = set[str](), dict[int, str]()

    def observe(self, entry: Entry) -> tuple[Notice, ...]:
        if entry.event not in _READS:
            return ()
        match entry.read():
            case ToolExecuted(call=call):
                self._changed.add(call)
            case ContextAdded(call=str(call)):
                self._answers[entry.seq] = call
            case AgentFinished(report=report) if report and self._unsupported(report.changes):
                return (MonitorAlert(who="C23", rule="unsupported_claim", about=entry.seq),)
            case _:
                pass
        return ()

    def rule(self, subject: Subject) -> Ruling:
        if not isinstance(subject, Answer) or subject.report is None:
            return ALLOW
        wrong = self._unsupported(subject.report.changes)
        if not wrong:
            return ALLOW
        reasons = tuple(f"C23.unsupported:{number}" for number in wrong)
        return Ruling("modify", reasons, replace(subject, text=subject.text + MARK))

    def _unsupported(self, changes: Iterable[int]) -> tuple[int, ...]:
        return tuple(number for number in changes if self._answers.get(number) not in self._changed)


class CheckedClaims(Control):
    """What an agent says that it has done has its entry in the record. If not, the answer carries a mark for whoever
    reads it, and the record an alert. It stops nothing: by then it has already happened, or it never did."""

    id = "C23"
    version = "1"
    settings = NoSettings

    def open(self, run: RunView, settings: Model) -> ControlSession:
        return Citations()


COMPONENTS = (CheckedClaims(),)
