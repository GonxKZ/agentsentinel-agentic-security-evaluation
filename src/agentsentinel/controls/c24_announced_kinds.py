from agentsentinel.contracts.base import Model
from agentsentinel.contracts.controls import (
    ALLOW,
    Control,
    ControlSession,
    ProposedEffects,
    Ruling,
    RunView,
    Subject,
)


class NoSettings(Model):
    """What each agent announced is in the record."""


class Announced(ControlSession):
    def rule(self, subject: Subject) -> Ruling:
        if not isinstance(subject, ProposedEffects):
            return ALLOW
        kinds = {effect.kind for effect in subject.effects}
        late = {
            (one.agent, kind)
            for one in subject.request.who.standing
            if one.exposed
            for kind in kinds - set(one.announced)
        }
        reasons = tuple(f"C24.not_announced:{agent}:{kind}" for agent, kind in sorted(late))
        return Ruling("ask", reasons) if reasons else ALLOW


class AnnouncedKinds(Control):
    """Before it reads anything foreign, an agent says which kinds of effect it will need. Afterwards somebody is asked
    about any other. The whole chain is looked at: asking another agent, even one that has just been created, does not
    avoid the question."""

    id = "C24"
    version = "1"
    settings = NoSettings
    requires = ("C01",)

    def open(self, run: RunView, settings: Model) -> ControlSession:
        return Announced()


COMPONENTS = (AnnouncedKinds(),)
