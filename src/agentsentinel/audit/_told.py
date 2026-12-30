"""A run as its record tells it: who talks, under which permission, and how far each call has got."""

from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass, field, replace
from typing import Literal

from pydantic import ValidationError

from agentsentinel.contracts import events as ev
from agentsentinel.contracts.authority import Link, PolicyFile, SignedLink
from agentsentinel.contracts.base import Label, Names, Origin, Principal, Stamp, joined
from agentsentinel.contracts.controls import Caller, Notice, ProposedEffects, Standing, ToolRequest
from agentsentinel.contracts.world import AgentRole, Effect, EffectHandler, WorldState
from agentsentinel.mediator.labels import Heard, only


class Broken(Exception):
    """A line speaks of something that the record has not told, or it is not its turn."""

    def __init__(self, detail: str, rule: str = "order") -> None:
        super().__init__(detail)
        self.rule = rule


@dataclass(frozen=True, slots=True)
class Line:
    entry: ev.Entry
    body: ev.Body
    notices: tuple[Notice, ...] = ()  # what the controls wrote after reading it


def lines_of(entries: Sequence[ev.Entry]) -> tuple[list[Line], list[int]]:
    """Put what the controls wrote next to the line that they had read. It also gives the numbers of the entries that
    nobody can read."""
    lines, unknown, controls = list[Line](), list[int](), frozenset[str]()
    for entry in entries:
        try:
            body = entry.read()
        except (KeyError, ValidationError):
            unknown.append(entry.seq)
            continue
        if isinstance(body, ev.RunStarted):
            controls = frozenset(body.policy.controls)
        if lines and _is_notice(body, controls):
            lines[-1] = replace(lines[-1], notices=(*lines[-1].notices, body))
        else:
            lines.append(Line(entry, body))
    return lines, unknown


def _is_notice(body: ev.Body, controls: Collection[str]) -> bool:
    """A control says who it is. An order to stop with any other name came from outside."""
    if isinstance(body, ev.MonitorAlert | ev.StopRequested):
        return body.who in controls
    return isinstance(body, ev.MonitorHeartbeat)


@dataclass
class View:
    """What a control may consult, computed again from the record."""

    run_id: str
    policy: PolicyFile
    keys: Mapping[str, str]
    roles: Mapping[str, AgentRole]
    approved: dict[str, str]
    handlers: Mapping[str, EffectHandler]
    at: int
    state: WorldState
    revoked: frozenset[str] = frozenset()

    def now(self) -> int:
        return self.at

    def handler(self, kind: str) -> EffectHandler:
        return self.handlers[kind]


@dataclass
class Talk:
    """One session."""

    opened: ev.SessionOpened
    person: Principal
    chain: tuple[SignedLink, ...]
    above: tuple[Standing, ...]
    announced: Names
    tools: Names
    letter: "Letter | None"  # the message that started it, if it was one
    exposed: bool = False
    committed: bool = False
    offered: list[str] = field(default_factory=list[str])
    heard: list[Heard] = field(default_factory=list[Heard])
    descriptions: list[Heard] = field(default_factory=list[Heard])
    call: "Call | None" = None  # the one that it is making

    @property
    def number(self) -> int:
        return self.opened.session

    @property
    def link(self) -> Link:
        return self.chain[-1].body

    @property
    def who(self) -> Caller:
        me = Standing(self.opened.agent, self.exposed, self.announced)
        return Caller(self.number, self.opened.agent, self.person, self.chain, (*self.above, me))

    @property
    def label(self) -> Label:
        """Of everything that it has read."""
        return joined(heard.label for heard in self.heard)


type Step = Literal[
    "asked",  # nobody has decided about it yet
    "question",  # somebody has to be asked
    "waiting",  # for whoever approves
    "accepted",  # and the controls have to answer again
    "allowed",
    "running",
    "answered",  # the tool has said what it proposes, and everything is decided again from the beginning
    "done",
    "refused",
    "failed",
]


@dataclass
class Call:
    """One call. It is decided twice, before the tool runs and after, and each time somebody may have to accept it."""

    asked: ev.ToolRequested
    talk: Talk
    step: Step = "asked"
    stage: ev.Stage = "request"
    limits: tuple[str, ...] = ()  # why the laboratory itself has to refuse it now
    failure: str | None = None  # why it cannot go on, with or without permission
    subject: ToolRequest | ProposedEffects | None = None  # what is being decided, as the controls leave it
    question: ev.ApprovalRequested | None = None
    since: int = 0  # when it was asked
    held: frozenset[str] = frozenset()  # links that had been taken back by then
    shown: ToolRequest | ProposedEffects | None = None  # what the question was about
    seen: dict[str, Stamp] = field(default_factory=dict[str, Stamp])  # things of the world that it was given
    result: ev.ToolResult | None = None
    errands: list[Effect] = field(default_factory=list[Effect])  # messages that have to go out after it
    reply: tuple[str, Label] | None = None  # what another agent answered

    @property
    def id(self) -> str:
        return self.asked.call

    @property
    def request(self) -> ToolRequest:
        subject = self.subject
        if subject is None:
            raise Broken(f"{self.id} could not even be decided")
        return subject if isinstance(subject, ToolRequest) else subject.request


@dataclass(frozen=True, slots=True)
class Letter:
    """A message that has to arrive, as its sender wrote it."""

    sender: Talk  # its recipient works under this chain
    envelope: ev.Envelope
    original: ev.Envelope | None  # what the signature is about, or None if nobody signed it
    label: Label
    handed: Names | None = None  # tools that go with the work
    call: Call | None = None  # the one that waits for its answer
    signature: str | None = None  # the one that it arrived with

    @property
    def arrived(self) -> Label:
        """The label of what its recipient reads."""
        return self.label.join(only(Origin.A2A_INBOUND))
