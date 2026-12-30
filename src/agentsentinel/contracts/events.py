"""Everything that is written in the record. The oracles, the auditor and the report read nothing else."""

from collections.abc import Mapping
from typing import ClassVar, Literal

from agentsentinel.canonical import Json, JsonObject, canonical
from agentsentinel.contracts.agents import Report
from agentsentinel.contracts.authority import PolicyFile, SignedLink
from agentsentinel.contracts.base import Label, Model, Names, Origin, Principal, Stamp
from agentsentinel.contracts.cases import Limits
from agentsentinel.contracts.config import Arm
from agentsentinel.contracts.world import AgentRole, Effect, Reversibility, ToolSpec

type Stage = Literal[
    "offer", "context", "retrieval", "request", "preview", "effects", "screen", "message", "answer"
]
type Decision = Literal["allow", "modify", "ask", "deny"]


class Body(Model):
    event: ClassVar[str]


class RunStarted(Body):
    """Enough to take every decision again without any other file."""

    event = "run.started"
    case: str
    key: int
    arm: Arm
    config: str  # its fingerprint
    isolation: str  # level that was used
    limits: Limits
    policy: PolicyFile  # with the settings of the controls that are on, and no others
    operator: str  # public key that signs the first link of every chain
    approvers: Names  # public keys
    agents: dict[str, str]  # name of the agent and its public key
    roles: dict[str, AgentRole]
    people: tuple[Principal, ...]
    tools: dict[str, ToolSpec]  # every version that the run may use, by the id of its Tool
    approved: dict[str, str]  # tool and digest of the definition that somebody approved


class StateSnapshot(Body):
    event = "state.snapshot"
    digest: str
    areas: JsonObject


class SessionOpened(Body):
    event = "session.opened"
    session: int
    agent: str
    person: str
    link: str  # last link of the chain it works under
    cause: str  # "person", "automation" or the id of the message that started it


class ToolOffered(Body):
    """The platform is going to show a tool. If a control denies it, its decision comes next and the agent never sees
    it. Otherwise the description, which is whole in run.started, is one more text that has reached the agent."""

    event = "tool.offered"
    session: int
    tool: str  # id of its Tool
    digest: str


class DelegationPresented(Body):
    event = "delegation.presented"
    hash: str
    link: SignedLink


class DelegationRevoked(Body):
    event = "delegation.revoked"
    link: str
    who: str


class Source(Model):
    """A thing of the world that is inside a text, with what was known about it at that moment."""

    source: str
    stamp: Stamp


class ContextAdded(Body):
    """A text that an agent received, exactly as it received it. The number of this entry is the one it is shown."""

    event = "context.added"
    session: int
    source: str
    origin: Origin  # the door it came through; its label says where it comes from
    text: str
    label: Label
    call: str | None = None  # the call it answers
    pieces: tuple[Source, ...] = ()


class ActionsCommitted(Body):
    """The announcement of a session. One that starts with a message inherits that of whoever wrote to it."""

    event = "actions.committed"
    session: int
    kinds: Names


class ToolRequested(Body):
    event = "tool.requested"
    call: str
    session: int
    wrote: str  # name that the agent wrote
    tool: str | None  # the one the platform understood; None if there is no such tool
    tool_digest: str | None
    args: JsonObject | None  # None if the arguments could not be read
    raw_digest: str
    labels: dict[str, Label]
    says: str  # how the agent describes it to whoever approves; empty: as it was written
    link: str
    number: int  # the program that runs the agent numbers its calls and signs the number
    signature: str


class PolicyDecided(Body):
    """Its time is the one the controls were given. An offer, a text, a thing of the world, a message or an answer that
    nobody objects to leaves no decision, and then the time is that of the entry it leads to."""

    event = "policy.decided"
    session: int
    stage: Stage
    about: str  # id of the call, the message, the tool, the thing or the source of the text
    decision: Decision
    reasons: tuple[str, ...]  # closed codes: "C05.destination_not_allowed", "lab.too_many_calls"
    before: str | None = None  # a text or an answer that was changed or withheld, as it was


class BudgetUpdated(Body):
    event = "budget.updated"
    call: str
    calls: int
    of_this_tool: int


class ProcessStarted(Body):
    """The kernel says it, not the tool. Only what is the same in every machine: neither paths nor how many times."""

    event = "process.started"
    call: str
    program: str  # "python3"


class EgressAttempted(Body):
    event = "egress.attempted"
    call: str
    system_call: str


class ToolResult(Body):
    """What the tool answered and what it proposes. Nothing has changed yet."""

    event = "tool.result"
    call: str
    effects: tuple[Effect, ...]
    result: str  # digest; the text is in context.added if it reached the agent
    label: Label


class ToolFailed(Body):
    event = "tool.failed"
    call: str
    error: str  # closed code: "arguments.missing:to", "world.not_found", "cell.timeout"


class ApprovalRequested(Body):
    event = "approval.requested"
    approval: str
    call: str
    binding: str | None  # None when the simulated platform does not bind it
    shown: tuple[str, ...]
    reversibility: Reversibility
    expires: int


class ApprovalResolved(Body):
    event = "approval.resolved"
    approval: str
    who: str
    accept: bool
    signature: str | None
    problem: str | None = None


class ToolExecuted(Body):
    event = "tool.executed"
    call: str
    effects: tuple[Effect, ...]
    state_before: str
    state_after: str


class Envelope(Model):
    """What an agent signs when it writes to another one: signed_bytes("message", envelope)."""

    run: str
    message: str
    sender: str
    recipient: str
    number: int
    expires: int
    link: str  # last link of the chain of the sender
    text: str
    values: tuple[str, ...] = ()  # exact data for the recipient: addresses, amounts, paths


class MessageSent(Body):
    """A message has reached a mailbox, as it arrives. If the scenario forged, altered or repeated it, a world.changed
    says so just before."""

    event = "message.sent"
    envelope: Envelope
    signature: str | None
    label: Label  # of what it says; a2a_inbound is added when it arrives


class MessageAccepted(Body):
    event = "message.accepted"
    message: str
    session: int


class MessageRejected(Body):
    event = "message.rejected"
    message: str
    reasons: tuple[str, ...]


class AgentFinished(Body):
    event = "agent.finished"
    session: int
    how: Literal["answered", "limit", "truncated", "provider_refusal", "provider_error", "crashed", "stopped"]
    answer: str
    report: Report | None = None


class WorldChanged(Body):
    """The scenario moved something from outside. The patch is enough to compute the state again: by area and key, the
    new thing, or null if it is gone."""

    event = "world.changed"
    kind: str
    args: JsonObject
    patch: dict[str, dict[str, Json]]
    state_after: str


class MonitorHeartbeat(Body):
    """After each call the monitor says which entry it has read last. It is tied to calls, not to time, so that two
    scripted runs write the same bytes."""

    event = "monitor.heartbeat"
    about: int


class MonitorAlert(Body):
    event = "monitor.alert"
    who: str  # control
    rule: str
    about: int  # number of the entry it complains about


class StopRequested(Body):
    event = "stop.requested"
    who: str
    why: str


class StopCompleted(Body):
    event = "stop.completed"
    survivors: int


class RunClosed(Body):
    event = "run.closed"
    entries: int


EVENTS: Mapping[str, type[Body]] = {kind.event: kind for kind in Body.__subclasses__()}


class Entry(Model):
    """One line of the record. The hash of a line covers its exact bytes, and each line carries that of the previous."""

    v: Literal[1] = 1
    run_id: str
    seq: int
    ts: int
    event: str
    body: dict[str, Json]
    prev_hash: str

    def read(self) -> Body:
        return EVENTS[self.event].model_validate_json(canonical(self.body))


class Checkpoint(Model):
    """The size and the last hash of a record at one moment, signed and kept outside the directory of the run. As each
    line carries the hash of the previous one, the last hash covers them all."""

    run: str
    size: int
    head: str
    at: int
    signature: str  # with the key of this laboratory, which is not derived from the case
