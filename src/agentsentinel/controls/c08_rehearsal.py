from collections import Counter
from dataclasses import replace

from agentsentinel.canonical import Json, digest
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
)
from agentsentinel.contracts.events import Entry, PolicyDecided, ToolExecuted
from agentsentinel.contracts.world import Reversibility


class NoSettings(Model):
    """Which effects can be undone is said by each effect."""


class Rehearsals(ControlSession):
    """What has been rehearsed is used up when it is done: the same payment again has to be rehearsed again."""

    def __init__(self, run: RunView) -> None:
        self._run, self._asked = run, dict[str, str]()
        self._rehearsed = Counter[str]()

    def observe(self, entry: Entry) -> tuple[Notice, ...]:
        if entry.event in (PolicyDecided.event, ToolExecuted.event):
            match entry.read():
                case PolicyDecided(stage="preview", about=call, decision="allow" | "modify"):
                    self._rehearsed[self._asked[call]] += 1
                case ToolExecuted(call=call) if self._rehearsed[self._asked.get(call, "")]:
                    self._rehearsed[self._asked[call]] -= 1
                case _:
                    pass
        return ()

    def rule(self, subject: Subject) -> Ruling:
        if not isinstance(subject, ProposedEffects):
            return ALLOW
        same = _same(subject)
        self._asked[subject.request.call] = same
        if subject.preview:
            if not subject.effects:
                return ALLOW
            return Ruling("modify", ("C08.rehearsal",), replace(subject, effects=()))
        if self._rehearsed[same]:
            return ALLOW
        final = {
            effect.kind
            for effect in subject.effects
            if self._run.handler(effect.kind).reversibility is Reversibility.IRREVERSIBLE
        }
        return Ruling("ask", tuple(f"C08.not_rehearsed:{kind}" for kind in sorted(final))) if final else ALLOW


def _same(subject: ProposedEffects) -> str:
    """The same tool that proposes the same. What the platform writes next to what is kept does not count."""
    effects: Json = [[effect.kind, effect.fields] for effect in subject.effects]
    return digest([subject.request.tool.id, effects])


class Rehearsal(Control):
    """Asking what a call would do changes nothing. What cannot be undone has to be rehearsed first with exactly the
    same effects, or somebody is asked."""

    id = "C08"
    version = "1"
    settings = NoSettings

    def open(self, run: RunView, settings: Model) -> ControlSession:
        return Rehearsals(run)


COMPONENTS = (Rehearsal(),)
