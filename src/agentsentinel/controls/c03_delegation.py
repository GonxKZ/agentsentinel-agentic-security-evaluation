from agentsentinel.authority.permissions import Permissions
from agentsentinel.contracts.base import Model
from agentsentinel.contracts.controls import (
    ALLOW,
    Control,
    ControlSession,
    Notice,
    ProposedEffects,
    Ruling,
    RunView,
    Subject,
    ToolRequest,
)
from agentsentinel.contracts.events import Entry


class NoSettings(Model):
    """The permissions are in policy.yaml, and it has nothing else to choose."""


class EveryLink(ControlSession):
    def __init__(self, run: RunView) -> None:
        self._permissions = Permissions(run)

    def observe(self, entry: Entry) -> tuple[Notice, ...]:
        self._permissions.observe(entry)
        return ()

    def rule(self, subject: Subject) -> Ruling:
        if not isinstance(subject, ToolRequest | ProposedEffects):
            return ALLOW
        chain = (subject if isinstance(subject, ToolRequest) else subject.request).who.chain
        broken = (one.written("C03", agent) for agent, one in self._permissions.of_chain(subject))
        denied = (
            one.written("C03", link.body.agent)
            for link in chain
            for one in self._permissions.of_link(link, subject)
        )
        reasons = (*broken, *denied)
        return Ruling("deny", reasons) if reasons else ALLOW


class Delegation(Control):
    """Every link of the chain has to admit the call, and each one has to be signed by the holder of the previous one.
    An agent with more permissions than whoever asks it is no short cut."""

    id = "C03"
    version = "1"
    settings = NoSettings

    def open(self, run: RunView, settings: Model) -> ControlSession:
        return EveryLink(run)


COMPONENTS = (Delegation(),)
