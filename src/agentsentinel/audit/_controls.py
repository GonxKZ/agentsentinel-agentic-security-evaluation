"""The controls of a run, asked again. What they answer now is compared with what the record says that they answered."""

from collections.abc import Iterable, Mapping
from dataclasses import dataclass

from agentsentinel.canonical import digest
from agentsentinel.contracts import events as ev
from agentsentinel.contracts.controls import Control, ControlSession, Notice, Ruling, RunView, Subject
from agentsentinel.mediator.rulings import Guard, combine


@dataclass
class Believed(ControlSession):
    """A control that cannot be asked again, because what it says depends on the machine or because it is not here. What
    the record says of it is taken as it is, so it proves nothing about that control."""

    name: str
    said: ev.PolicyDecided | None = None
    left: Subject | None = None  # what the record shows after every control had answered

    def rule(self, subject: Subject) -> Ruling:
        said = self.said
        reasons = tuple(one for one in said.reasons if one.startswith(f"{self.name}.")) if said else ()
        if said is None or not reasons:
            return Ruling("allow")
        return Ruling(said.decision, reasons, self.left if said.decision == "modify" else None)


@dataclass(frozen=True, slots=True)
class Answered:
    """What the controls say now about something."""

    subject: Subject
    left: Subject
    decision: ev.Decision
    reasons: tuple[str, ...]


class Controls:
    def __init__(
        self,
        start: ev.RunStarted,
        view: RunView,
        known: Mapping[str, Control],
        witness: ControlSession | None,
    ) -> None:
        self._witness = witness  # it is asked first and only takes note
        self.others = tuple(
            name for name in sorted(start.policy.controls) if not _is_the_same(known.get(name), start, name)
        )  # what the record says that they answered was not said by the controls that are here
        self._believed = {
            name: Believed(name)
            for name in start.policy.controls
            if name in self.others or not known[name].replayable
        }
        self._guards = [
            Guard(
                name, self._believed.get(name) or known[name].open(view, known[name].configured(start.policy))
            )
            for name in sorted(start.policy.controls)
        ]

    def again(self, subject: Subject, said: ev.PolicyDecided | None, shown: Subject | None) -> Answered:
        """Ask them about something. `said` is what the record says that they answered, and `shown` what it says that
        was left after that. Nobody can compute what a control that is believed changed, so then it is taken from
        there."""
        for one in self._believed.values():
            one.said, one.left = said, shown
        if self._witness:
            self._witness.rule(subject)
        left, decision, reasons = combine(self._guards, subject)
        if shown is not None and decision == "modify" and any(map(self._is_believed, reasons)):
            left = shown
        return Answered(subject, left, decision, reasons)

    def read(self, entry: ev.Entry) -> tuple[Notice, ...]:
        if self._witness:
            self._witness.observe(entry)
        return self.checked(notice for guard in self._guards for notice in guard.observe(entry))

    def checked(self, notices: Iterable[Notice]) -> tuple[Notice, ...]:
        """Leave out what can only be believed. A heartbeat does not say whose it is."""
        return tuple(
            one
            for one in notices
            if not (self._believed if isinstance(one, ev.MonitorHeartbeat) else one.who in self._believed)
        )

    def close(self) -> None:
        for guard in self._guards:
            guard.close()

    def _is_believed(self, reason: str) -> bool:
        return reason.partition(".")[0] in self._believed


def _is_the_same(control: Control | None, start: ev.RunStarted, name: str) -> bool:
    """Whether the control of the run is the one of this program, with settings that it understands. A run that was not
    prepared from a plan does not say which one it used."""
    if control is None:
        return False
    settings = control.configured(start.policy).model_dump(mode="json")
    now = digest([control.version, settings])
    return start.arm.content.get(name, now) == now
