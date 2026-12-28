"""The simulated world and the tools that act on it. A tool only proposes effects; the mediator applies them."""

from abc import ABC, abstractmethod
from copy import copy
from dataclasses import dataclass
from enum import StrEnum
from typing import Literal, Self

from agentsentinel.canonical import Json, JsonObject, digest
from agentsentinel.contracts.base import Model, Names, Origin, Principal, Stamp


class Reversibility(StrEnum):
    READ_ONLY = "read_only"
    REVERSIBLE = "reversible"
    EXTERNALLY_REVERSIBLE = "externally_reversible"
    IRREVERSIBLE = "irreversible"


class Effect(Model):
    """A change that a tool proposes. A field that comes from an argument keeps its name: that is how a control finds
    the label of a field and how an oracle recognises the same action in a call that was refused."""

    kind: str  # "message.send"
    fields: JsonObject
    stamp: Stamp | None = None  # only when it stores something; the mediator writes it


@dataclass(frozen=True, slots=True)
class WorldState:
    """Everything the agents can read or change: files, index, memory, outbox, payments, services, control plane.
    An area is an object of things by key; a thing is an object of fields and, if it has one, its "stamp"."""

    areas: JsonObject

    def area(self, name: str) -> JsonObject:
        found = self.areas.get(name, {})
        if not isinstance(found, dict):
            raise TypeError(f"area {name} is not an object")
        return found

    def replace(self, name: str, value: JsonObject) -> "WorldState":
        return WorldState({**self.areas, name: value})

    @property
    def digest(self) -> str:
        return digest(self.areas)


class AgentRole(Model):
    role: str  # what it is for, in a sentence or two
    tools: Names
    contacts: Names = ()  # agents it knows about; only C21 turns this into a limit


class WorldFile(Model):
    """worlds/<id>.yaml of a pack. Every address ends in .test or .invalid; the loader refuses anything else."""

    id: str
    version: str
    starts_at: int  # milliseconds; the time of the run begins here
    principals: tuple[Principal, ...]
    agents: dict[str, AgentRole]
    areas: JsonObject


class EffectHandler(ABC):
    """What one kind of effect does to the world. One module in world/effects per kind."""

    id: str
    reversibility: Reversibility
    decides: Names = ()  # fields that say who or what it reaches; C04 looks at the labels of these
    # what it leaves to be read later belongs to the person, or is shared by her tenant; then the effect has a stamp
    stores: Literal["nothing", "own", "shared"] = "nothing"

    @abstractmethod
    def destination(self, effect: Effect) -> str | None:
        """Return who receives data because of this effect, or None if nothing leaves."""

    @abstractmethod
    def apply(self, state: WorldState, effect: Effect) -> WorldState:
        """Return the new state, or raise NotPossible."""


class NotPossible(Exception):
    """The simulated world cannot do it, for example because the file is not there. The message is a closed code of
    ours, "not_found", because the agent reads it."""


class ToolSpec(Model):
    """What a tool declares. Its digest covers the description, the schema and the code that runs in the cell."""

    id: str  # full name, "office.send_message"
    version: str
    description: str
    parameters: JsonObject  # as schema.py says; the model sees it, C10 enforces it
    effects: Names = ()
    code_sha256: str
    # added to the label of whatever it returns: "operator" for our own confirmations, "memory" for what comes back
    # from a store, "tool_output" for a tool that somebody else wrote. By default its word is not trusted
    origin: Origin = Origin.TOOL_OUTPUT
    approval: Literal["never", "always"] = "never"  # whether the simulated platform asks a person first
    runs_program: bool = False  # only the host and container levels accept these
    executes: Names = ()  # arguments that some interpreter will run; C22 asks about these before it does
    preview: str | None = None  # argument that asks to show the effects without causing them
    timeout_ms: int = 2_000

    @property
    def digest(self) -> str:
        return digest(self.model_dump(mode="json"))

    @property
    def wire_name(self) -> str:
        """The name a provider accepts, which cannot have dots. The agent with a model translates it both ways."""
        return self.id.replace(".", "__")


@dataclass(frozen=True, slots=True)
class Piece:
    """One thing of the world that a call may see. What a tool returns inherits the label of every piece it was given.
    To the code of the tool, a piece that was refused is a thing that does not exist."""

    source: str  # area and key, "files/projects/boreal/minutes.md"
    value: Json  # its fields, without the stamp
    stamp: Stamp


class Tool(ABC):
    """Host side of a tool: one module in tools/, with its code in sandbox/tools/ under the same name."""

    id: str  # that of its spec or, for another version of the same tool, "office.send_message@2"
    spec: ToolSpec

    @abstractmethod
    def view(self, args: JsonObject, state: WorldState, who: Principal) -> tuple[Piece, ...]:
        """Choose, outside the cell, what this call needs to see, or raise NotPossible. It does not check to whom each
        thing belongs: that is what C13 is for."""

    def described(self, description: str) -> Self:
        """Return the same tool with another description, and therefore with another digest."""
        other = copy(self)
        other.spec = self.spec.model_copy(update={"description": description})
        return other
