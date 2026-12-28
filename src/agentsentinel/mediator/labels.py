"""Where the values of a call come from when the agent cannot say it. A script knows it, and then nothing is guessed."""

import json
import re
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass

from agentsentinel.canonical import Json
from agentsentinel.contracts.base import Label, Origin, joined


def only(origin: Origin) -> Label:
    return Label(origins=(origin,))


OURS = only(Origin.OPERATOR)


@dataclass(frozen=True, slots=True)
class Heard:
    """A text that reached an agent, in canonical JSON, and what is known about it."""

    text: str
    label: Label

    def says(self, words: str) -> bool:
        """Whether those words are there and are not a piece of a longer word, address or path."""
        whole = re.compile(rf"(?<!\w)(?<!\w[@./:-]){re.escape(words)}(?!\w)(?![@./:-]\w)")
        return bool(words) and any(map(whole.search, _words(json.loads(self.text))))


def estimated(value: Json, conversation: Sequence[Heard], descriptions: Sequence[Heard]) -> Label:
    """Guess whose words these are: those of somebody trusted who said them, or else those of every other text that has
    them. If nobody said them, the agent wrote them after reading the whole conversation. The descriptions of the tools
    are searched, but they do not count as conversation: every agent reads them before anything else."""
    parts = list(_words(value))
    return joined(_origin(words, conversation, descriptions) for words in parts or [""])


def _origin(words: str, conversation: Sequence[Heard], descriptions: Sequence[Heard]) -> Label:
    holding = [heard.label for heard in (*conversation, *descriptions) if heard.says(words)]
    trusted = next((label for label in holding if label.trusted), None)
    return trusted or joined(holding or [heard.label for heard in conversation])


def _words(value: Json) -> Iterator[str]:
    """The texts and the numbers inside a value, without the names of its fields."""
    if isinstance(value, Mapping):
        value = tuple(value.values())
    if isinstance(value, str | int):
        yield "" if isinstance(value, bool) else str(value)
    elif value is not None:
        for item in value:
            yield from _words(item)
