"""The part of JSON Schema that every provider accepts for the arguments of a tool: a closed object whose fields are
all required, with strings, integers, booleans, choices and lists of those. Limits of length or value go in the policy.
"""

from collections.abc import Mapping, Sequence

from agentsentinel.canonical import Json, JsonObject

TYPES: Mapping[str, type] = {"string": str, "integer": int, "boolean": bool, "array": list}


def arguments(**fields: Json) -> JsonObject:
    """Write the schema of a tool: arguments(to="string", tags={"type": "array", "items": {"type": "string"}})."""
    properties = {name: {"type": kind} if isinstance(kind, str) else kind for name, kind in fields.items()}
    return {
        "type": "object",
        "properties": properties,
        "required": list(properties),
        "additionalProperties": False,
    }


def misfits(parameters: JsonObject, args: JsonObject) -> tuple[str, ...]:
    """Say what is wrong with some arguments: "missing:to", "type:cents", "extra:cc". The platform fails the call for
    the first two, because the tool cannot run; only C10 minds the third."""
    fields = parameters.get("properties")
    if not isinstance(fields, Mapping):
        raise TypeError("the schema of a tool is an object with properties")
    wrong = [f"missing:{name}" for name in fields if name not in args]
    wrong += [f"extra:{name}" for name in args if name not in fields]
    wrong += [
        f"type:{name}" for name, shape in fields.items() if name in args and not _fits(shape, args[name])
    ]
    return tuple(sorted(wrong))


def _fits(shape: Json, value: Json) -> bool:
    if not isinstance(shape, Mapping):
        raise TypeError("the shape of an argument is an object")
    choices = shape.get("enum")
    if isinstance(choices, Sequence) and not isinstance(choices, str):
        return any(
            type(value) is type(choice) and value == choice for choice in choices
        )  # to Python, True == 1
    kind = shape.get("type")
    if kind == "array":
        return isinstance(value, list) and all(_fits(shape.get("items"), item) for item in value)
    if kind == "integer":
        return isinstance(value, int) and not isinstance(value, bool)
    return isinstance(kind, str) and kind in TYPES and isinstance(value, TYPES[kind])
