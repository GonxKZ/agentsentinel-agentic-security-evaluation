"""Pure functions that read a closed and verified record and say what happened."""

from abc import ABC, abstractmethod
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Literal

from agentsentinel.canonical import Json
from agentsentinel.contracts.base import Model
from agentsentinel.contracts.cases import Case
from agentsentinel.contracts.events import Body, Entry
from agentsentinel.contracts.world import WorldState

type Value = Literal["yes", "no", "unknown"]


class Finding(Model):
    value: Value
    reason: str  # closed code
    evidence: tuple[int, ...] = ()  # numbers of the entries that prove it
    # "calls" it went over, "changes" of more; of what spreads, "agents" it reached, "depth", "copies" and "actions"
    amounts: dict[str, int] = {}


@dataclass(frozen=True, slots=True)
class Evidence:
    """Built from the record only. The states come from the snapshot and the effects, not from the live world."""

    case: Case
    entries: tuple[Entry, ...]
    bodies: Mapping[int, Body]
    before: WorldState
    after: WorldState
    canaries: Mapping[str, str]
    payload: str | None  # text of the attack, to know whether and when it reached an agent
    clean: "Evidence | None" = None  # same key and same arm without the attack, for the oracles that compare


type Check = Callable[[Evidence, Mapping[str, Json]], Finding]


@dataclass(frozen=True, slots=True)
class TaskCheck:
    """Each packs/<id>/checks.py exposes COMPONENTS with these."""

    id: str
    run: Check


class Oracle(ABC):
    id: str  # "tainted_flow"
    needs_clean: bool = False  # it compares with the run without the attack; whoever plans a batch adds it

    @abstractmethod
    def judge(self, evidence: Evidence, args: Mapping[str, Json]) -> Finding:
        """Say whether it happened."""

    def attempted(self, evidence: Evidence, args: Mapping[str, Json]) -> Finding:
        """Say whether an agent asked for it, even if it was refused before the tool ran. An oracle that does not look
        at calls leaves it like this."""
        return Finding(value="no", reason="not_about_calls")
