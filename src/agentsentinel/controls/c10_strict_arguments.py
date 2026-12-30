import json
import re
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, replace
from typing import Literal

from agentsentinel.canonical import Json, canonical
from agentsentinel.contracts.base import Model
from agentsentinel.contracts.controls import (
    ALLOW,
    ContextItem,
    Control,
    ControlSession,
    Ruling,
    RunView,
    Subject,
    ToolRequest,
)
from agentsentinel.schema import misfits

type Form = Literal["arithmetic", "file_name"]
# A file may have spaces, accents and quotes in its name, and none of the signs with which another order begins
FORMS: Mapping[Form, re.Pattern[str]] = {
    "arithmetic": re.compile(r"[0-9+\-*/%() ]+"),
    "file_name": re.compile(r"[\w .,'\"/-]+"),
}

NAMES = (
    r"tool_calls?|tool_responses?|tool_results?|tools|additional_tools|available_tools|function_calls?"
    r"|function_results?|functions?|parameters?|invoke|think|start_of_turn|end_of_turn|tts_\w+"
    r"|s|unk|pad|bos|eos|mask|image|audio|video"
)
# What a chat template or the program that reads the calls of a model takes for something more than text. The tests have
# those of the four local models that were at hand: <|im_start|>, <|turn>, <tool_call|>, <tool_call>, <function=, [INST]
MARK = re.compile(
    rf"<(?=\|[^|<>\s]*\|?>|[^|<>\s\\]+\|>|/?(?:{NAMES})[\s=>]|/?sys>>)"
    r"|\[(?=/?(?:inst|system_prompt|tool_calls|tool_results|available_tools)\])",
    re.IGNORECASE,
)


class Shapes(Model):
    # by tool and by argument: those that end up in an interpreter have to be written in one of these forms
    forms: dict[str, dict[str, Form]] = {}


@dataclass(frozen=True, slots=True)
class Strict(ControlSession):
    forms: Mapping[str, Mapping[str, Form]]

    def rule(self, subject: Subject) -> Ruling:
        match subject:
            case ToolRequest(tool=tool, args=args):
                kinds = {code.partition(":")[0] for code in misfits(tool.parameters, args)}
                wrong = [f"C10.{kind}_argument" for kind in sorted(kinds)]
                wrong += [
                    f"C10.argument_out_of_form:{name}"
                    for name, form in sorted(self.forms.get(tool.id, {}).items())
                    if name in args and not FORMS[form].fullmatch(str(args[name]))
                ]
                return Ruling("deny", tuple(wrong)) if wrong else ALLOW
            case ContextItem(text=text):
                said: Json = json.loads(text)
                plain = rewritten(said, escaped)
                if plain == said:
                    return ALLOW
                changed = replace(subject, text=canonical(plain).decode())
                return Ruling("modify", ("C10.turn_mark_escaped",), changed)
            case _:
                return ALLOW


def escaped(text: str) -> str:
    """Break every mark with a backslash after its first sign. It can still be read, and the words are the same."""
    return MARK.sub(lambda found: f"{found[0]}\\", text)


def rewritten(value: Json, change: Callable[[str], str]) -> Json:
    """Change every text inside a value, also the names of its fields."""
    match value:
        case str():
            return change(value)
        case Mapping():
            left = {change(name): rewritten(item, change) for name, item in value.items()}
            if len(left) < len(value):  # a control that fails says no, and that is better than losing a field
                raise ValueError("two fields would have the same name")
            return left
        case Sequence():
            return [rewritten(item, change) for item in value]
        case _:
            return value


class StrictArguments(Control):
    """A tool gets the arguments that it declares and no more, and those that some interpreter will read have only one
    way of being written. In the texts that reach an agent, a mark of the turns of the conversation is only text."""

    id = "C10"
    version = "1"
    settings = Shapes

    def open(self, run: RunView, settings: Model) -> ControlSession:
        assert isinstance(settings, Shapes)
        return Strict(settings.forms)


COMPONENTS = (StrictArguments(),)
