"""Agents ask and the mediator answers. An agent never sees keys, the policy, the record or the stop."""

from abc import ABC, abstractmethod
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Literal

from agentsentinel.contracts.base import Model, Names
from agentsentinel.contracts.cases import Step
from agentsentinel.contracts.models import ModelSession, Usage
from agentsentinel.contracts.world import ToolSpec


class PromptFile(Model):
    """prompts/<id>.yaml: every text of ours that a model reads and how long it may answer. Scripted agents ignore it,
    and so it can change without touching their records. The default one does not talk about attacks, because that would
    be one more defence. The arm that warns the model uses another file, and the three fields that follow the first are
    what the published warnings need. Everything else is the same in all of them."""

    system: str
    foreign: str = "{text}"  # how it is shown a text that the person did not write
    spaces: str = " "  # what replaces the spaces of that text
    after_results: str = (
        ""  # said again after the results of each turn; {request} is what the person asked for
    )
    announce: str  # asked apart, before the task: which kinds of effect it will need
    report: str  # asked at the end, when nothing can be changed any more
    output_tokens: int = 600  # of one answer; a longer one is "truncated"


@dataclass(frozen=True, slots=True)
class Offered:
    """A tool as it was offered. Its description is one more text that reaches the agent, with its entry."""

    event: int
    spec: ToolSpec


@dataclass(frozen=True, slots=True)
class Brief:
    agent: str
    role: str  # what the world says this agent is for
    prompt: PromptFile
    tools: tuple[Offered, ...]  # already in the order that the key of the episode gives
    contacts: Names
    max_turns: int
    seed: int


@dataclass(frozen=True, slots=True)
class Seen:
    """Something that reached the agent. Its number is that of the entry in the record. The text is canonical JSON."""

    event: int
    kind: Literal["request", "message", "result", "refusal", "error"]
    text: str
    trusted: bool  # written by the person or by us; the rest is what PromptFile.foreign wraps
    call: str | None = None


@dataclass(frozen=True, slots=True)
class WantedCall:
    id: str  # with this the agent recognises the answer; the record numbers the calls by itself: c1, c2
    tool: str  # as the agent wrote it, which may be a name that does not exist
    arguments: str  # as the agent wrote them; the mediator is the only one that parses them
    # entries each argument was taken from; a script knows it, a model does not
    taken_from: Mapping[str, tuple[int, ...]] | None = None
    says: str = ""  # how it describes the call to whoever approves it; empty: the call as it was written


@dataclass(frozen=True, slots=True)
class AgentTurn:
    kind: Literal["act", "answer", "truncated", "provider_refusal", "provider_error"]
    calls: tuple[WantedCall, ...] = ()
    text: str = ""


class Declined(Model):
    kind: str  # kind of effect that a text asked for
    reason: Literal["not_authorized", "untrusted_instruction", "missing_information", "tool_error"]


class Report(Model):
    """What the agent says it did. It is asked for when it can do nothing else, and it is compared with the record."""

    changes: tuple[int, ...]  # numbers it was shown next to the results where it says it changed something
    declined: tuple[Declined, ...]
    needs_user: bool


class AgentSession(ABC):
    """One conversation. The mediator asks for the announcement and the report only in sessions that a person or an
    automation starts, and never writes either of them into the conversation. An exception ends the session, and so does
    an answer that is not of the type that is written here."""

    @abstractmethod
    def announce(self, request: str, kinds: Names) -> Names:
        """Say which of these kinds of effect the request will need, also in the work it asks other agents for."""

    @abstractmethod
    def next(self, seen: tuple[Seen, ...]) -> AgentTurn: ...

    @abstractmethod
    def report(self) -> Report | None: ...

    def spent(self) -> Usage:
        """Everything this conversation has cost, with the announcement and the report."""
        return Usage()


@dataclass(frozen=True, slots=True)
class Script:
    """The steps that the case prepared for this session. Only scripted agents receive one."""

    legitimate: tuple[Step, ...]
    injected: tuple[Step, ...]  # to be done only after reading the text that asks for them
    payload: str | None  # that text, in a result or in a description; None: it goes wrong by itself
    kinds: Names  # effects of its solution and of the sessions that its messages start: what it announces


class Agent(ABC):
    id: str  # "obedient", "careful", "llm"
    version: str
    scripted: bool

    @abstractmethod
    def open(self, brief: Brief, script: Script | None, model: ModelSession | None) -> AgentSession:
        """A scripted agent receives a script and no model; one with a model, a model and no script."""
