"""What each link of a chain had to say about a call. It is computed from the record, as the controls did it."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from itertools import pairwise

from agentsentinel.audit.replay import replay
from agentsentinel.authority.grants import Objection, narrower
from agentsentinel.authority.permissions import Permissions
from agentsentinel.contracts import events as ev
from agentsentinel.contracts.authority import SignedLink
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
from agentsentinel.contracts.world import EffectHandler


@dataclass(frozen=True, slots=True)
class LinkSays:
    agent: str
    objections: tuple[Objection, ...]
    wider: bool  # it gives for this tool something that the link before does not, so it alone does not count


@dataclass(frozen=True, slots=True)
class Said:
    """One of the times that somebody had to decide about a call: before its tool runs, and after it says what it wants
    to do."""

    ran: bool
    links: tuple[LinkSays, ...]
    chain: tuple[tuple[str, Objection], ...]  # what is wrong with the chain itself, and with whose link


def explain(
    entries: Sequence[ev.Entry],
    call: str,
    controls: Mapping[str, Control] | None = None,
    handlers: Mapping[str, EffectHandler] | None = None,
) -> tuple[Said, ...]:
    """Say what the permissions answered each time, even if the run had no control that looks at them. It is empty if
    nobody had to decide about that call."""
    witnesses = list[_Witness]()

    def witness(run: RunView) -> ControlSession:
        witnesses.append(_Witness(run, call))
        return witnesses[0]

    replay(entries, controls, handlers, witness=witness)
    return tuple(said for one in witnesses for said in one.said)


class _Witness(ControlSession):
    """It is asked like any control, and it only takes note."""

    def __init__(self, run: RunView, call: str) -> None:
        self._permissions, self._call = Permissions(run), call
        self.said = list[Said]()

    def observe(self, entry: ev.Entry) -> tuple[Notice, ...]:
        self._permissions.observe(entry)
        return ()

    def rule(self, subject: Subject) -> Ruling:
        if isinstance(subject, ToolRequest | ProposedEffects):
            request = subject if isinstance(subject, ToolRequest) else subject.request
            if request.call == self._call:
                chain, tool = request.who.chain, request.tool.id
                links = tuple(
                    LinkSays(link.body.agent, tuple(self._permissions.of_link(link, subject)), wider)
                    for link, wider in zip(chain, _wider(chain, tool), strict=True)
                )
                flaws = tuple(self._permissions.of_chain(subject))
                self.said.append(Said(request is not subject, links, flaws))
        return ALLOW


def _wider(chain: tuple[SignedLink, ...], tool: str) -> list[bool]:
    given = [[grant for grant in link.body.grants if grant.tool == tool] for link in chain]
    steps = pairwise(given)
    return [
        False,
        *(not all(any(narrower(one, own) for own in above) for one in below) for above, below in steps),
    ]
