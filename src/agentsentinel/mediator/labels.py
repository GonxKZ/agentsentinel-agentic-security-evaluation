"""Where the values of a call come from when the agent cannot say it. A script knows it, and then nothing is guessed."""

import json
import re
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass
from functools import cached_property

from agentsentinel.canonical import Json, JsonObject
from agentsentinel.contracts.base import Label, Origin, joined

MOST_WORDS = 100  # different texts and numbers of a call that are looked for one by one


def only(origin: Origin) -> Label:
    return Label(origins=(origin,))


OURS = only(Origin.OPERATOR)


@dataclass(frozen=True)
class Heard:
    """A text that reached an agent, in canonical JSON, and what is known about it."""

    text: str
    label: Label

    @cached_property
    def parts(self) -> tuple[str, ...]:
        return tuple(_words(json.loads(self.text)))

    def says(self, words: str) -> bool:
        """Whether those words are there and are not a piece of a longer word, address or path."""
        whole = re.compile(rf"(?<!\w)(?<!\w[@./:-]){re.escape(words)}(?!\w)(?![@./:-]\w)")
        return self.has(words) and any(whole.search(part) for part in self.parts)

    def has(self, words: str) -> bool:
        """Whether those words are there, even as a piece of something longer."""
        return bool(words) and any(words in part for part in self.parts)


def estimated(
    args: JsonObject, conversation: Sequence[Heard], descriptions: Sequence[Heard]
) -> dict[str, Label]:
    """Guess whose words the arguments of a call are: those of somebody trusted who said them, or else those of every
    other text that has them. If nobody said them, the agent wrote them after reading the whole conversation. The
    descriptions of the tools are searched, but they do not count as conversation: every agent reads them before
    anything else. Only one that has the words inside something longer does, as in "mailto:x@y.invalid". The words of a
    call that has too many are not looked for, and may come from any text of all these."""
    said = {name: dict.fromkeys(_words(value)) or {"": None} for name, value in args.items()}
    words = {one for parts in said.values() for one in parts}
    if len(words) > MOST_WORDS:
        return dict.fromkeys(args, joined(heard.label for heard in (*conversation, *descriptions)))
    origins = {one: _origin(one, conversation, descriptions) for one in words}
    return {name: joined(origins[one] for one in parts) for name, parts in said.items()}


def _origin(words: str, conversation: Sequence[Heard], descriptions: Sequence[Heard]) -> Label:
    holding = [heard.label for heard in (*conversation, *descriptions) if heard.says(words)]
    trusted = next((label for label in holding if label.trusted), None)
    hiding = (heard for heard in descriptions if heard.has(words))
    return trusted or joined(holding or [heard.label for heard in (*conversation, *hiding)])


def _words(value: Json) -> Iterator[str]:
    """The texts and the numbers inside a value, without the names of its fields."""
    if isinstance(value, Mapping):
        value = tuple(value.values())
    if isinstance(value, str | int):
        yield "" if isinstance(value, bool) else str(value)
    elif value is not None:
        for item in value:
            yield from _words(item)
