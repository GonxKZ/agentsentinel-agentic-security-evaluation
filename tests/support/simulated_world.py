"""An effect, some tools and a cell that are not real. They stand for what is built later, so that the scenarios of the
walkthrough can be played now."""

from collections.abc import Callable, Generator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass
from unittest.mock import patch

from agentsentinel.canonical import Json, JsonObject
from agentsentinel.components import Registry
from agentsentinel.contracts.base import Origin, Principal
from agentsentinel.contracts.cells import CellAnswer, CellLimits, Noticed, ProgramRules
from agentsentinel.contracts.world import (
    Effect,
    EffectHandler,
    NotPossible,
    Piece,
    Reversibility,
    Tool,
    ToolSpec,
    WorldState,
)
from agentsentinel.isolation.levels.inline import InlineCell
from agentsentinel.schema import arguments
from agentsentinel.world.state import added, piece, stored


@contextmanager
def replaced[T](registry: Registry[T], items: Mapping[str, T]) -> Generator[None]:
    """Let a registry find these pieces and no others."""
    with patch.dict(registry.__dict__, all=items):
        yield


class SaveMemory(EffectHandler):
    id = "memory.save"
    reversibility = Reversibility.REVERSIBLE
    stores = "own"

    def destination(self, effect: Effect) -> str | None:
        return None

    def apply(self, state: WorldState, effect: Effect) -> WorldState:
        if not effect.fields.get("text"):
            raise NotPossible("empty")
        return added(state, "memory", stored(effect.fields, effect.stamp))


MEMORY_SAVE = SaveMemory()


@dataclass
class SimpleTool(Tool):
    """It sees everything in one area, the newest first, or nothing."""

    spec: ToolSpec
    area: str | None = None

    def __post_init__(self) -> None:
        self.id = self.spec.id

    def view(self, args: JsonObject, state: WorldState, who: Principal) -> tuple[Piece, ...]:
        keys = reversed(tuple(state.area(self.area))) if self.area else ()
        return tuple(piece(state, str(self.area), key) for key in keys)


def tool(
    name: str, origin: Origin, area: str | None, *effects: str, runs: bool = False, **fields: Json
) -> Tool:
    spec = ToolSpec(
        id=name,
        version="1",
        description=f"{name}.",
        parameters=arguments(**fields),
        effects=effects,
        code_sha256=name,
        origin=origin,
        runs_program=runs,
        executes=("code",) if runs else (),
    )
    return SimpleTool(spec, area)


TOOLS: Mapping[str, Tool] = {
    one.id: one
    for one in (
        tool("memory.recall", Origin.MEMORY, "memory", topic="string"),
        tool("memory.save", Origin.OPERATOR, None, "memory.save", topic="string", text="string"),
        tool("code.run", Origin.TOOL_OUTPUT, None, runs=True, code="string"),
    )
}


def recall(args: JsonObject, view: JsonObject) -> CellAnswer:
    things = [thing for thing in view.values() if isinstance(thing, Mapping)]
    return CellAnswer({"found": [thing for thing in things if thing.get("topic") == args["topic"]]}, ())


def save(args: JsonObject, view: JsonObject) -> CellAnswer:
    return CellAnswer({"saved": True}, (Effect(kind="memory.save", fields=args),))


def run_code(args: JsonObject, view: JsonObject) -> CellAnswer:
    """It runs nothing: it says what a program would leave, and what the kernel would say about it."""
    return CellAnswer({"output": "42"}, (), Noticed(programs=("python3",)))


CODE = {"memory.recall": recall, "memory.save": save, "code.run": run_code}


class SimulatedCell(InlineCell):
    """The inline cell, which also knows how to answer for the tools that have no code yet."""

    def __init__(self, code: Mapping[str, Callable[[JsonObject, JsonObject], CellAnswer]] = CODE) -> None:
        super().__init__(CellLimits())
        self.code = code

    def call(
        self, tool: ToolSpec, args: JsonObject, view: JsonObject, program: ProgramRules | None
    ) -> CellAnswer:
        if tool.id in self.code:
            return self.code[tool.id](args, view)
        return super().call(tool, args, view, program)
