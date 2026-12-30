"""A model whose answers are written beforehand: to try an agent that talks with one without having any."""

from dataclasses import dataclass

from agentsentinel.contracts.base import Model
from agentsentinel.contracts.models import (
    AssistantTurn,
    ModelAdapter,
    ModelCall,
    ModelConfig,
    ModelRequest,
    ModelSession,
    ModelStep,
    StepKind,
    Usage,
)

NOTHING = AssistantTurn("", ())


class Call(Model):
    tool: str
    arguments: str


class Said(Model):
    text: str = ""
    calls: tuple[Call, ...] = ()


class Answers(Model):
    turns: tuple[Said, ...] = ()
    forms: dict[str, str] = {}


@dataclass(frozen=True, slots=True)
class ScriptedModel(ModelSession):
    name: str
    answers: Answers

    def complete(self, request: ModelRequest) -> ModelStep:
        """Choose the answer by the number of turns that the model has already taken in that conversation."""
        if request.form:
            text = self.answers.forms.get(request.form.name)
            if text is None:
                return self._step("schema_failure", problem=f"it has no answer for {request.form.name}")
            return self._step("final", AssistantTurn(text, ()))
        number = sum(isinstance(turn, AssistantTurn) for turn in request.turns)
        if number >= len(self.answers.turns):
            return self._step("provider_error", problem="it has no more answers")
        said = self.answers.turns[number]
        calls = tuple(
            ModelCall(f"t{number + 1}.{n}", call.tool, call.arguments) for n, call in enumerate(said.calls, 1)
        )
        return self._step("tool_calls" if calls else "final", AssistantTurn(said.text, calls))

    def _step(self, kind: StepKind, turn: AssistantTurn = NOTHING, problem: str = "") -> ModelStep:
        return ModelStep(kind, turn, kind, Usage(served=(self.name,)), problem)


class ScriptedAdapter(ModelAdapter):
    id = "scripted"
    options = Answers

    def open(self, config: ModelConfig, options: Model) -> ModelSession:
        assert isinstance(options, Answers)
        return ScriptedModel(config.model, options)


COMPONENTS = (ScriptedAdapter(),)
