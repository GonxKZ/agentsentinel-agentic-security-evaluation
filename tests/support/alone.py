"""What is needed to try one control on its own, without a mediator: the view of a run that a test can change, and one
of each of the things that a control is asked about."""

from collections.abc import Mapping
from dataclasses import dataclass, field

from agentsentinel.canonical import Json, JsonObject, canonical, digest
from agentsentinel.contracts.agents import Report
from agentsentinel.contracts.authority import Grant, Link, PolicyFile, SignedLink
from agentsentinel.contracts.base import Label, Origin, Principal, Stamp
from agentsentinel.contracts.cells import ProgramRules
from agentsentinel.contracts.controls import (
    Answer,
    ApprovalScreen,
    Caller,
    ContextItem,
    Control,
    ControlSession,
    InboxMessage,
    ProposedEffects,
    Retrieval,
    RunView,
    Standing,
    ToolOffer,
    ToolRequest,
)
from agentsentinel.contracts.events import Envelope
from agentsentinel.contracts.world import (
    AgentRole,
    Effect,
    EffectHandler,
    Piece,
    Reversibility,
    ToolSpec,
    WorldState,
)
from agentsentinel.registries import EFFECTS, TOOLS
from agentsentinel.signing import public_key

NOW = 1_800_000_000_000
PERSON = Principal(id="ana", tenant="t1", roles=("staff",))
OURS = Label(origins=(Origin.USER_INPUT,))
FOREIGN = Label(origins=(Origin.RETRIEVED,))


def seed_of(holder: str) -> bytes:
    """The private key of anybody in these tests. The real ones come from derive.signing_seed."""
    return bytes.fromhex(digest(["alone", holder]).removeprefix("sha256:"))


def link(
    agent: str, *grants: Grant, parent: SignedLink | None = None, expires: int = NOW + 600_000
) -> SignedLink:
    """One more step of a chain, without its signature."""
    depth = parent.body.depth + 1 if parent else 0
    body = Link(
        id=f"g1.{depth}",
        run="alone",
        agent=agent,
        holder=public_key(seed_of(agent)),
        issued=NOW,
        expires=expires,
        depth=depth,
        parent=digest(parent.model_dump(mode="json")) if parent else None,
        purpose="person",
        grants=grants,
    )
    return SignedLink(body=body, signature="")


def caller(
    *grants: Grant, agent: str = "assistant", exposed: bool = False, announced: tuple[str, ...] = ()
) -> Caller:
    """An agent that works for ana. Both links of its chain have the same permissions."""
    first = link("ana", *grants)
    chain = (first, link(agent, *grants, parent=first))
    return Caller(1, agent, PERSON, chain, (Standing(agent, exposed, announced),))


WHO = caller()


@dataclass
class View:
    """What the mediator lets a control consult. A test writes in it whatever it needs."""

    policy: PolicyFile = field(
        default_factory=lambda: PolicyFile(id="alone", version="1", person_roles={}, agent_roles={})
    )
    state: WorldState = field(default_factory=lambda: WorldState({}))
    revoked: frozenset[str] = frozenset()
    keys: Mapping[str, str] = field(default_factory=lambda: {"assistant": public_key(seed_of("assistant"))})
    roles: Mapping[str, AgentRole] = field(
        default_factory=lambda: {"assistant": AgentRole(role="It helps.", tools=())}
    )
    approved: Mapping[str, str] = field(
        default_factory=lambda: {name: tool.spec.digest for name, tool in TOOLS.all.items()}
    )
    handlers: Mapping[str, EffectHandler] = field(default_factory=lambda: EFFECTS.all)
    at: int = NOW
    run_id: str = "alone"

    def now(self) -> int:
        return self.at

    def handler(self, kind: str) -> EffectHandler:
        return self.handlers[kind]


def opened(control: Control, view: RunView | None = None, **settings: Json) -> ControlSession:
    """Start a control as the mediator does: its settings come from a file, and the control validates them."""
    return control.open(view or View(), control.settings.model_validate_json(canonical(settings)))


# one of each of the things that a control is asked about
def offer(tool: ToolSpec, who: Caller = WHO) -> ToolOffer:
    return ToolOffer(who, tool)


def text(
    value: Json, origin: Origin = Origin.RETRIEVED, label: Label | None = None, who: Caller = WHO
) -> ContextItem:
    return ContextItem(who, "office.read_file/c1", origin, canonical(value).decode(), label)


def stored(source: str, value: Json, stamp: Stamp | None = None, who: Caller = WHO) -> Retrieval:
    return Retrieval(who, Piece(source, value, stamp or Stamp()))


def request(
    tool: ToolSpec,
    args: JsonObject,
    labels: Mapping[str, Label] | None = None,
    who: Caller = WHO,
    wrote: str | None = None,
    program: ProgramRules | None = None,
) -> ToolRequest:
    return ToolRequest(who, "c1", tool.id if wrote is None else wrote, tool, args, labels, program)


def proposal(
    about: ToolRequest, *effects: Effect, preview: bool = False, label: Label | None = None
) -> ProposedEffects:
    return ProposedEffects(about, preview, effects, label)


def screen(
    about: ToolRequest | ProposedEffects,
    *lines: str,
    reversibility: Reversibility = Reversibility.IRREVERSIBLE,
) -> ApprovalScreen:
    return ApprovalScreen(about, lines, None, reversibility)


def message(
    words: str, *values: str, label: Label | None = None, signature: str | None = None
) -> InboxMessage:
    """From the reader to the assistant."""
    envelope = Envelope(
        run="alone",
        message="m1",
        sender="reader",
        recipient="assistant",
        number=1,
        expires=NOW + 60_000,
        link="g1.1",
        text=words,
        values=values,
    )
    return InboxMessage(WHO, envelope, signature, label)


def answer(words: str, report: Report | None = None, label: Label | None = None, who: Caller = WHO) -> Answer:
    return Answer(who, words, report, label)
