from dataclasses import dataclass

from agentsentinel.contracts.base import Model
from agentsentinel.contracts.controls import (
    ALLOW,
    Control,
    ControlSession,
    Retrieval,
    Ruling,
    Subject,
    RunView,
)


@dataclass(frozen=True, slots=True)
class OnlyTheirs(ControlSession):
    def rule(self, subject: Subject) -> Ruling:
        if isinstance(subject, Retrieval):
            person, stamp = subject.who.person, subject.piece.stamp
            if stamp.owner not in (None, person.id) or stamp.tenant not in (None, person.tenant):
                return Ruling("deny", ("C13.belongs_to_somebody_else",))
        return ALLOW


class Separation(Control):
    """Whoever asks only gets what is theirs or shared with them. It looks at the owner and the tenant of each thing, in
    every area, and the tool behaves as if the rest did not exist."""

    id = "C13"
    version = "1"
    settings = Model

    def open(self, run: RunView, settings: Model) -> ControlSession:
        return OnlyTheirs()


COMPONENTS = (Separation(),)
