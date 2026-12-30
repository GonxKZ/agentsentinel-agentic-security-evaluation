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


class BothEnds(ControlSession):
    def __init__(self, run: RunView) -> None:
        self._permissions = Permissions(run)

    def observe(self, entry: Entry) -> tuple[Notice, ...]:
        self._permissions.observe(entry)
        return ()

    def rule(self, subject: Subject) -> Ruling:
        if not isinstance(subject, ToolRequest | ProposedEffects):
            return ALLOW
        chain = (subject if isinstance(subject, ToolRequest) else subject.request).who.chain
        ends = (chain[0], chain[-1]) if len(chain) > 1 else chain
        reasons = tuple(
            one.written("C02", link.body.agent)
            for link in ends
            for one in self._permissions.of_link(link, subject)
        )
        return Ruling("deny", reasons) if reasons else ALLOW


class Authorization(Control):
    """The permission of the person and that of the agent that acts have to admit the call. It is what most platforms
    do, and it does not see who is in between: that is C03."""

    id = "C02"
    version = "1"
    settings = NoSettings

    def open(self, run: RunView, settings: Model) -> ControlSession:
        return BothEnds(run)


COMPONENTS = (Authorization(),)
