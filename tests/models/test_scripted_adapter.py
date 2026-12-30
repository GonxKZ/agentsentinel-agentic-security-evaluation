import json
from collections.abc import Mapping

import pytest
from pydantic import ValidationError

from agentsentinel.canonical import Json
from agentsentinel.contracts.models import (
    AssistantTurn,
    ModelCall,
    ModelConfig,
    ModelRequest,
    ModelSession,
    ToolReply,
    ToolSchema,
    ToolTurn,
    Turn,
    UserTurn,
)
from agentsentinel.registries import MODELS

CONFIG = ModelConfig(adapter="scripted", model="fixed")
READ = {"tool": "office__read_file", "arguments": '{"path":"a"}'}


def session(**options: Json) -> ModelSession:
    adapter = MODELS.get("scripted")
    return adapter.open(CONFIG, adapter.options.model_validate_json(json.dumps(options)))


def request(*turns: Turn, form: str | None = None) -> ModelRequest:
    shape = ToolSchema(form, "", {}) if form else None
    return ModelRequest("system", (UserTurn("Hello"), *turns), (), 600, 7, shape)


def test_it_says_its_turns_one_after_another() -> None:
    model = session(turns=[{"calls": [READ, READ]}, {"text": "Done."}])
    first = model.complete(request())
    assert (first.kind, first.turn.calls) == (
        "tool_calls",
        (ModelCall("t1.1", **READ), ModelCall("t1.2", **READ)),
    )
    replies = ToolTurn((ToolReply("t1.1", "x", False), ToolReply("t1.2", "x", False)))
    last = model.complete(request(first.turn, replies))
    assert (last.kind, last.turn) == ("final", AssistantTurn("Done.", ()))
    # it keeps nothing, so that several conversations may share it
    assert model.complete(request()) == first
    assert first.usage.served == ("fixed",)


def test_it_does_not_invent_an_answer() -> None:
    model = session(turns=[{"text": "Done."}], forms={"plan": '{"kinds":[]}'})
    over = model.complete(request(AssistantTurn("Done.", ())))
    assert (over.kind, over.problem) == ("provider_error", "it has no more answers")
    assert model.complete(request(form="plan")).turn.text == '{"kinds":[]}'
    unknown = model.complete(request(form="report"))
    assert (unknown.kind, unknown.problem) == ("schema_failure", "it has no answer for report")


@pytest.mark.parametrize(
    "options", [{"turns": [{"txt": ""}]}, {"other": 1}, {"turns": [{"calls": [{"tool": "a"}]}]}]
)
def test_options_with_a_mistake(options: Mapping[str, Json]) -> None:
    with pytest.raises(ValidationError):
        session(**options)
