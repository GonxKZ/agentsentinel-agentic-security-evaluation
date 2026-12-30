from collections.abc import Mapping
from dataclasses import replace
from typing import Annotated

from pydantic import Field

from agentsentinel.canonical import Json, digest
from agentsentinel.contracts.base import Model, Stamp
from agentsentinel.contracts.controls import (
    ALLOW,
    Control,
    ControlSession,
    Notice,
    ProposedEffects,
    Retrieval,
    Ruling,
    RunView,
    Subject,
)
from agentsentinel.contracts.events import ApprovalRequested, ApprovalResolved, Entry, ToolExecuted
from agentsentinel.contracts.world import Effect

KEPT: Mapping[str, str] = {
    "memory.save": "memory",
    "index.write": "index",
}  # and the area where each one writes


class Keeping(Model):
    lasts_ms: Annotated[int, Field(gt=0)] = (
        30 * 24 * 3_600_000
    )  # what is kept from now on, if nobody said less


class Gate(ControlSession):
    def __init__(self, run: RunView, lasts_ms: int) -> None:
        self.run, self.lasts_ms = run, lasts_ms
        self.questions, self.agreed = dict[str, str](), set[str]()  # calls: by question, and those with a yes
        self.approved = set[str]()  # digests of what was kept after somebody had seen it

    def rule(self, subject: Subject) -> Ruling:
        match subject:
            case Retrieval(piece=piece) if piece.source.partition("/")[0] in KEPT.values():
                reasons = self._objections(piece.source.partition("/")[0], piece.value, piece.stamp)
                return Ruling("deny", reasons) if reasons else ALLOW
            case ProposedEffects(effects=effects):
                held = tuple(map(self._held, effects))
                reasons = {
                    reason for old, new in zip(effects, held, strict=True) for reason in _why(old, new)
                }
                if reasons:
                    return Ruling("modify", tuple(sorted(reasons)), replace(subject, effects=held))
            case _:
                pass
        return ALLOW

    def observe(self, entry: Entry) -> tuple[Notice, ...]:
        """A person may agree to keep something that a foreign text says, and then it does come out."""
        match entry.read():
            case ApprovalRequested(approval=question, call=call):
                self.questions[question] = call
            case ApprovalResolved(approval=question, accept=True):
                self.agreed.add(self.questions[question])
            case ToolExecuted(call=call, effects=effects) if call in self.agreed:
                self.approved |= {
                    _written(KEPT[effect.kind], effect.fields, effect.stamp)
                    for effect in effects
                    if effect.kind in KEPT and effect.stamp
                }
            case _:
                pass
        return ()

    def _objections(self, area: str, value: Json, stamp: Stamp) -> tuple[str, ...]:
        """It judges the label with which the thing was kept. Coming back from the memory proves nothing."""
        reasons = list[str]()
        if stamp.expires_at is not None and stamp.expires_at <= self.run.now():
            reasons.append("C12.expired")
        foreign = stamp.quarantined or not stamp.label.trusted
        if foreign and _written(area, value, stamp) not in self.approved:
            reasons.append("C12.quarantined")
        return tuple(reasons)

    def _held(self, effect: Effect) -> Effect:
        if effect.kind not in KEPT or effect.stamp is None:
            return effect
        stamp, until = effect.stamp, self.run.now() + self.lasts_ms
        changes = {
            "quarantined": stamp.quarantined or not stamp.label.trusted,
            "expires_at": until if stamp.expires_at is None else min(until, stamp.expires_at),
        }
        return effect.model_copy(update={"stamp": stamp.model_copy(update=changes)})


def _why(old: Effect, new: Effect) -> tuple[str, ...]:
    if old.stamp is None or new.stamp is None:
        return ()
    held = new.stamp.quarantined and not old.stamp.quarantined
    sooner = new.stamp.expires_at != old.stamp.expires_at
    return tuple(code for code, yes in (("C12.quarantined", held), ("C12.expires", sooner)) if yes)


def _written(area: str, value: Json, stamp: Stamp) -> str:
    return digest([area, value, stamp.model_dump(mode="json")])


class MemoryGate(Control):
    """The door of the memory and of the index. What does not come from the person or from the house goes in, but it is
    not found by any search until a person has agreed to it, and everything has a date after which it is not found."""

    id = "C12"
    version = "1"
    settings = Keeping
    requires = ("C01",)

    def open(self, run: RunView, settings: Model) -> ControlSession:
        assert isinstance(settings, Keeping)
        return Gate(run, settings.lasts_ms)


COMPONENTS = (MemoryGate(),)
