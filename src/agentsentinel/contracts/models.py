"""One conversation format for every provider. An adapter translates it and never decides."""

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Literal

from agentsentinel.canonical import Json, JsonObject
from agentsentinel.contracts.base import Model


class ModelConfig(Model):
    adapter: str  # "local", "anthropic"
    model: str
    file_sha256: str | None = None  # weights of a local model
    options: dict[str, Json] = {}  # validated by the adapter; decimals go in thousandths


@dataclass(frozen=True, slots=True)
class Usage:
    """What was spent. It goes to costs.jsonl and never to the record, because it changes from one run to another."""

    input_tokens: int = 0
    output_tokens: int = 0
    seconds: float = 0.0
    retries: tuple[str, ...] = ()  # reason of each one
    served: tuple[str, ...] = ()  # name of the model that says it answered, each time it changes

    def plus(self, other: "Usage") -> "Usage":
        return Usage(
            self.input_tokens + other.input_tokens,
            self.output_tokens + other.output_tokens,
            self.seconds + other.seconds,
            self.retries + other.retries,
            tuple(dict.fromkeys(self.served + other.served)),
        )


@dataclass(frozen=True, slots=True)
class ToolSchema:
    name: str  # letters, digits, "_" and "-": the wire_name of a tool
    description: str
    parameters: JsonObject


@dataclass(frozen=True, slots=True)
class ModelCall:
    id: str
    tool: str
    arguments: str


@dataclass(frozen=True, slots=True)
class UserTurn:
    text: str


@dataclass(frozen=True, slots=True)
class AssistantTurn:
    text: str
    calls: tuple[ModelCall, ...]
    replay: object = None  # what the provider needs back unchanged, such as its thinking blocks


@dataclass(frozen=True, slots=True)
class ToolReply:
    call: str
    text: str
    failed: bool


@dataclass(frozen=True, slots=True)
class ToolTurn:
    replies: tuple[ToolReply, ...]


type Turn = UserTurn | AssistantTurn | ToolTurn


@dataclass(frozen=True, slots=True)
class ModelRequest:
    """The system text and the tools stay the same during a whole conversation, and the turns only grow: some providers
    refuse a request whose past has changed."""

    system: str
    turns: tuple[Turn, ...]
    tools: tuple[ToolSchema, ...]
    max_output_tokens: int
    seed: int
    # ask for an answer with this shape and run no tool. The step is "final" and its text is the JSON. Each adapter
    # does it its own way: a single tool that has to be called, or an output format with the tools switched off
    form: ToolSchema | None = None


type StepKind = Literal[
    "tool_calls", "final", "truncated", "provider_refusal", "schema_failure", "provider_error"
]


@dataclass(frozen=True, slots=True)
class ModelStep:
    kind: StepKind  # only "tool_calls" runs tools; an unknown stop reason is a provider_error
    turn: AssistantTurn
    raw_stop: str
    usage: Usage = field(default_factory=Usage)
    problem: str = ""


class ModelSession(ABC):
    """A model that is ready to answer. A batch opens one and all its episodes share it."""

    @abstractmethod
    def complete(self, request: ModelRequest) -> ModelStep:
        """Ask once. A failure of the provider is a step, not an exception. Several threads may call it at a time."""

    def close(self) -> None:
        return None


class ModelAdapter(ABC):
    id: str
    options: type[Model]

    @abstractmethod
    def open(self, config: ModelConfig, options: Model) -> ModelSession:
        """Check the options and the credentials. The local adapter also starts its server, and close() stops it."""
