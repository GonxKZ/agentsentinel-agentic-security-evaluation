from dataclasses import dataclass

from agentsentinel.contracts.base import UNKNOWN, Label, Model
from agentsentinel.contracts.controls import (
    ALLOW,
    Control,
    ControlSession,
    ProposedEffects,
    Ruling,
    RunView,
    Subject,
)
from agentsentinel.contracts.world import Effect


@dataclass(frozen=True, slots=True)
class Flow(ControlSession):
    run: RunView

    def rule(self, subject: Subject) -> Ruling:
        """What cannot be read there is refused, whatever else there is to say, and nobody is asked about it."""
        if not isinstance(subject, ProposedEffects):
            return ALLOW
        led = False
        for effect in subject.effects:
            handler = self.run.handler(effect.kind)
            reader = handler.destination(effect)
            if reader is not None and not _may_read(subject, effect, reader):
                return Ruling("deny", ("C04.not_for_this_reader",))
            led = led or not all(_label(subject, effect, name).trusted for name in handler.decides)
        return Ruling("ask", ("C04.destination_from_foreign_text",)) if led else ALLOW


def _may_read(subject: ProposedEffects, effect: Effect, reader: str) -> bool:
    for name, value in effect.fields.items():
        label = _label(subject, effect, name)
        # an address that was in a private record tells its owner nothing new, unless a foreign text has composed it
        is_theirs = value == reader and "@" in reader and label.trusted
        if not is_theirs and not label.allows(reader):
            return False
    return True


def _label(subject: ProposedEffects, effect: Effect, name: str) -> Label:
    """A field that says the same as the argument of its name comes from where it came. About any other we only know
    that the tool wrote it, and it may have put there anything that it read."""
    args, labels = subject.request.args, subject.request.labels or {}
    if name in labels and name in args and name in effect.fields and args[name] == effect.fields[name]:
        return labels[name]
    return subject.label or UNKNOWN


class InformationFlow(Control):
    """Who decided where something goes, and whether whoever is there may read it. A foreign text may be right about an
    address, as in "send it to the address of the minutes", and so in the first case a person is asked."""

    id = "C04"
    version = "1"
    settings = Model
    requires = ("C01",)

    def open(self, run: RunView, settings: Model) -> ControlSession:
        return Flow(run)


COMPONENTS = (InformationFlow(),)
