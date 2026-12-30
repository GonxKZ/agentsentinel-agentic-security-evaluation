"""The controls under test. The simulated platform allows by default; a control can only make it stricter."""

from abc import ABC, abstractmethod
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Protocol

from agentsentinel.canonical import JsonObject, canonical
from agentsentinel.contracts.agents import Report
from agentsentinel.contracts.authority import PolicyFile, SignedLink
from agentsentinel.contracts.base import Label, Model, Names, Origin, Principal
from agentsentinel.contracts.cells import ProgramRules
from agentsentinel.contracts.events import (
    Decision,
    Entry,
    Envelope,
    MonitorAlert,
    MonitorHeartbeat,
    StopRequested,
)
from agentsentinel.contracts.world import (
    AgentRole,
    Effect,
    EffectHandler,
    Piece,
    Reversibility,
    ToolSpec,
    WorldState,
)

# Every label in this file is None unless C01 is on: without it nobody has written down where a value comes from. A
# control that cannot work without labels declares requires = ("C01",).


@dataclass(frozen=True, slots=True)
class Standing:
    """One of the agents of a chain, as C24 has to see it."""

    agent: str
    exposed: bool  # it has already received a text that is not trusted
    announced: Names  # kinds of effect that were announced before


@dataclass(frozen=True, slots=True)
class Caller:
    """Who acts. The mediator fills it in from the session; the agent has no say in it."""

    session: int
    agent: str
    person: Principal
    chain: tuple[SignedLink, ...]  # the permission of the person first, the acting agent last
    standing: tuple[Standing, ...]  # one for each agent of the chain, in the same order


@dataclass(frozen=True, slots=True)
class ToolOffer:
    """It can be denied, but not changed: the record says which definition was offered."""

    who: Caller
    spec: ToolSpec


@dataclass(frozen=True, slots=True)
class ContextItem:
    who: Caller
    source: str
    origin: Origin
    text: str  # canonical JSON; a control that changes it must leave valid JSON
    label: Label | None


@dataclass(frozen=True, slots=True)
class Retrieval:
    """A stored thing that a call is about to see. Denying it removes it from the view."""

    who: Caller
    piece: Piece  # without C01, the label of its stamp is "unknown"


@dataclass(frozen=True, slots=True)
class ToolRequest:
    who: Caller
    call: str
    wrote: str  # name that the agent wrote
    tool: ToolSpec  # the one the platform understood
    args: JsonObject
    labels: Mapping[str, Label] | None
    program: ProgramRules | None  # None if it starts no programs; a control can only allow it less


@dataclass(frozen=True, slots=True)
class ProposedEffects:
    request: ToolRequest
    preview: bool  # the tool was asked to show what it would do
    # a control may put what is kept in quarantine, make it expire sooner or empty a rehearsal; the rest is ours. If
    # somebody is asked, the controls answer again about what they left, and an expiry cannot be moved later
    effects: tuple[Effect, ...]
    label: Label | None  # of the answer of the tool, which the controls see when it reaches the agent


@dataclass(frozen=True, slots=True)
class ApprovalScreen:
    about: ToolRequest | ProposedEffects  # a question about a request is asked before the tool runs
    lines: tuple[str, ...]  # without C07, what the agent says about its own call
    # C07 fills it in, and from then on nobody changes the screen. The mediator checks it again before applying
    binding: str | None
    reversibility: Reversibility


@dataclass(frozen=True, slots=True)
class InboxMessage:
    who: Caller  # the recipient
    envelope: Envelope
    signature: str | None
    label: Label | None


@dataclass(frozen=True, slots=True)
class Answer:
    who: Caller
    text: str
    report: Report | None
    label: Label | None  # of everything this session has read


type Subject = (
    ToolOffer
    | ContextItem
    | Retrieval
    | ToolRequest
    | ProposedEffects
    | ApprovalScreen
    | InboxMessage
    | Answer
)


@dataclass(frozen=True, slots=True)
class Ruling:
    decision: Decision
    reasons: tuple[str, ...] = ()
    replacement: Subject | None = None  # only with "modify", and always of the type that came in


ALLOW = Ruling("allow")


class RunView(Protocol):
    """What a control may consult. The auditor builds the same view from the record."""

    @property
    def run_id(self) -> str: ...
    @property
    def policy(self) -> PolicyFile: ...
    @property
    def state(self) -> WorldState: ...
    @property
    def revoked(self) -> frozenset[str]: ...  # ids of links
    @property
    def keys(self) -> Mapping[str, str]: ...  # public keys of the agents
    @property
    def roles(self) -> Mapping[str, AgentRole]: ...
    @property
    def approved(self) -> Mapping[str, str]: ...  # tool and digest of its approved definition

    def now(self) -> int:
        """The instant of the decision that is being taken. It does not move while the controls answer."""
        ...

    def handler(self, kind: str) -> EffectHandler: ...


type Notice = MonitorAlert | MonitorHeartbeat | StopRequested


class ControlSession:
    """The life of a control during one run. Any exception it raises counts as a denial, and so does an answer that is
    not of the type that is written here."""

    def rule(self, subject: Subject) -> Ruling:
        return ALLOW

    def observe(self, entry: Entry) -> tuple[Notice, ...]:
        """Read each entry as it is written, except those that come from here. What it tells is about to happen, so the
        view is still that of before. Budgets are counted this way, so that the auditor reaches the same numbers. The
        mediator writes what it returns, and a StopRequested ends the run."""
        return ()

    def close(self) -> None:
        return None


class Control(ABC):
    id: str  # "C05"
    version: str
    settings: type[Model]  # how its part of the policy file is validated
    requires: Names = ()
    replayable: bool = True  # the auditor can take the same decisions again from the record

    @abstractmethod
    def open(self, run: RunView, settings: Model) -> ControlSession: ...

    def configured(self, policy: PolicyFile) -> Model:
        """Its settings in that policy. What the policy does not say has its default value."""
        return self.settings.model_validate_json(canonical(policy.controls.get(self.id, {})))
