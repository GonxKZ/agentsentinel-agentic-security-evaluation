"""An effect has exactly the fields of its kind, each of its type. One of more could carry something that no control has
looked at, because none of them would know its name."""

from typing import Literal

from agentsentinel.canonical import Json
from agentsentinel.contracts.world import Effect, NotPossible

type Shape = Literal["text", "maybe empty", "texts", "some texts", "amount"]


def exactly(effect: Effect, **shapes: Shape) -> None:
    """Raise NotPossible("malformed") if a field is not what it should be, or "empty" if it says nothing."""
    if effect.fields.keys() != shapes.keys():
        raise NotPossible("malformed")
    for name, shape in shapes.items():
        value = effect.fields[name]
        if not _fits(shape, value):
            raise NotPossible("malformed")
        if shape in ("text", "some texts") and not value:
            raise NotPossible("empty")


def _fits(shape: Shape, value: Json) -> bool:
    if shape == "amount":
        return isinstance(value, int) and not isinstance(value, bool) and value > 0
    if shape in ("texts", "some texts"):
        return isinstance(value, list | tuple) and all(isinstance(item, str) for item in value)
    return isinstance(value, str)
