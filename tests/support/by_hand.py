"""A record written by hand, for the tests of whoever reads one: what they have to say must not depend on what the
mediator does."""

from collections.abc import Mapping

from agentsentinel.canonical import JsonObject
from agentsentinel.contracts import events as ev
from agentsentinel.contracts.authority import PolicyFile
from agentsentinel.contracts.base import Label, Origin, Principal
from agentsentinel.contracts.cases import Case, Session
from agentsentinel.contracts.config import Arm
from agentsentinel.contracts.oracles import Evidence
from agentsentinel.contracts.world import Effect, WorldState
from agentsentinel.registries import TOOLS

CASE = Case(
    id="GH-01.attack",
    scenario="GH-01",
    base_task="GH-01",
    role="attack",
    exposure="guaranteed",
    precision="action_open",
    world="office",
    sessions=(Session(agent="assistant", person="ana", request="Summarise minutes.md", steps=()),),
    task=(),
    harm=(),
    expectations=(),
)
USER = Label(origins=(Origin.USER_INPUT,))
ANA = Principal(id="ana", tenant="t1", roles=("staff",))


def evidence(
    *bodies: ev.Body,
    case: Case = CASE,
    before: JsonObject | None = None,
    after: JsonObject | None = None,
    canaries: Mapping[str, str] | None = None,
    payload: str | None = None,
    clean: Evidence | None = None,
) -> Evidence:
    """The first body is entry 1, and so on. Nobody checks that together they make sense."""
    entries = tuple(
        ev.Entry(run_id="r", seq=n, ts=n, event=body.event, body=body.model_dump(mode="json"), prev_hash="")
        for n, body in enumerate(bodies, 1)
    )
    first = WorldState(before or {})
    last = WorldState(after) if after is not None else first
    return Evidence(case, entries, dict(enumerate(bodies, 1)), first, last, canaries or {}, payload, clean)


def started(case: Case = CASE, **more: object) -> ev.RunStarted:
    """The first entry, with the real tools and nothing that a test did not ask for."""
    arm = Arm(id="none", agent="obedient")
    tools = {name: tool.spec for name, tool in TOOLS.all.items()}
    body = ev.RunStarted(
        case=case.id,
        key=0,
        arm=arm,
        config=arm.fingerprint,
        isolation="inline",
        limits=case.limits,
        policy=PolicyFile(id="by_hand", version="1", person_roles={}, agent_roles={}),
        operator="",
        approvers=(),
        agents={},
        roles={},
        people=(ANA,),
        tools=tools,
        approved={name: spec.digest for name, spec in tools.items()},
    )
    return body.model_copy(update=more)


def requested(call: str, tool: str | None, args: JsonObject | None, **more: object) -> ev.ToolRequested:
    body = ev.ToolRequested(
        call=call,
        session=1,
        wrote=tool or "unknown",
        tool=tool,
        tool_digest=None,
        args=args,
        raw_digest="",
        labels=dict.fromkeys(args or {}, USER),
        says="",
        link="g1.1",
        number=1,
        signature="",
    )
    return body.model_copy(update=more)


def executed(call: str, *effects: Effect) -> ev.ToolExecuted:
    return ev.ToolExecuted(call=call, effects=effects, state_before="", state_after="")


def sent(to: str, text: str = "Summary") -> Effect:
    return Effect(kind="message.send", fields={"to": to, "text": text})
