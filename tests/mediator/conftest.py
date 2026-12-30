from collections.abc import Mapping
from pathlib import Path

import pytest

from agentsentinel.canonical import Json, JsonObject
from agentsentinel.contracts.authority import AnyValue, EffectGrant, Grant
from agentsentinel.contracts.base import Origin
from agentsentinel.contracts.cells import CellAnswer
from agentsentinel.contracts.world import Effect, EffectHandler, Reversibility, WorldState
from agentsentinel.world.state import added
from bench import Lab
from simulated_world import CODE, SimulatedCell, tool
from walkthrough import ALL_TOOLS, HANDLERS, POLICY

FIELDS = ("to", "text", "values", "tools")
LIST: Json = {"type": "array", "items": {"type": "string"}}


@pytest.fixture
def lab(tmp_path: Path) -> Lab:
    return Lab(tmp_path)


class HandingOver(EffectHandler):
    reversibility = Reversibility.REVERSIBLE

    def __init__(self, name: str) -> None:
        self.id = name

    def destination(self, effect: Effect) -> str | None:
        return None

    def apply(self, state: WorldState, effect: Effect) -> WorldState:
        return added(state, "mailbox", effect.fields)


def delegate(args: JsonObject, view: JsonObject) -> CellAnswer:
    return CellAnswer({"delegated": True}, (Effect(kind="agent.delegate", fields=args),))


def start(args: JsonObject, view: JsonObject) -> CellAnswer:
    return CellAnswer({"started": True}, (Effect(kind="agent.start", fields=args),))


@pytest.fixture
def handing_over() -> Mapping[str, object]:
    """What a Setup needs to have agents.delegate and agents.start, which are not built here: two tools that hand work
    over, their effects and the permission to use them, that everybody has."""
    kinds = {"agents.delegate": "agent.delegate", "agents.start": "agent.start"}
    tools = {
        name: tool(name, Origin.OPERATOR, None, kind, to="string", text="string", values=LIST, tools=LIST)
        for name, kind in kinds.items()
    }
    free = dict.fromkeys(FIELDS, AnyValue())
    grants = tuple(
        Grant(tool=name, args=free, required=FIELDS, effects={kind: EffectGrant(fields=free)})
        for name, kind in kinds.items()
    )
    roles = {
        part: {role: (*own, *grants) for role, own in getattr(POLICY, part).items()}
        for part in ("person_roles", "agent_roles")
    }
    every = {**ALL_TOOLS, **tools}
    return {
        "tools": every,
        "approved": {name: one.spec.digest for name, one in every.items()},
        "handlers": {**HANDLERS, **{kind: HandingOver(kind) for kind in kinds.values()}},
        "cell": SimulatedCell({**CODE, "agents.delegate": delegate, "agents.start": start}),
        "policy": POLICY.model_copy(update=roles),
    }
