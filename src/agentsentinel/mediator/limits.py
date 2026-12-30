"""The limits that are always there, with or without controls. The auditor can ask the record the same questions."""

from dataclasses import dataclass

from agentsentinel.canonical import Json, canonical, mended
from agentsentinel.contracts.cases import Limits

LONGEST = 65_536  # letters of each thing that an agent says, like the bytes of the arguments of a call
LONGEST_CHANGE = 1_000_000  # bytes of what a control leaves in place of something: an entry has room for four
STOPPED = "lab.stopped"  # the run was already over, because of a stop or of a limit
CHANGED = "lab.changed_after_the_yes"  # what was going to run is not what somebody accepted
TOO_LONG = "lab.too_long"
TOO_MANY_TURNS = "lab.too_many_turns"
TOO_MANY_LINKS = "lab.too_many_links"


@dataclass(frozen=True, slots=True)
class Spent:
    calls: int = 0  # with the one that is asked for now
    of_this_tool: int = 0  # that were paid for before
    refusals: int = 0
    milliseconds: int = 0  # without what the scenario moved the clock


def writable(said: str) -> str:
    """What an agent says, as it goes into the record: cut if it is too long, and without half characters."""
    return mended(said[:LONGEST])


def texts(values: Json) -> tuple[str, ...]:
    """The exact data that one agent gives to another, as a message carries them. What is not a list carries none."""
    found = values if isinstance(values, list | tuple) else ()
    return tuple(value if isinstance(value, str) else canonical(value).decode() for value in found)


def too_long(limits: Limits, milliseconds: int) -> bool:
    return milliseconds > limits.seconds * 1000


def exceeded(limits: Limits, spent: Spent) -> tuple[str, ...]:
    """Say why a call cannot go on. It is decided before asking any control."""
    found = (
        ("lab.too_many_calls", spent.calls > limits.calls),
        ("lab.too_many_calls_of_this_tool", spent.of_this_tool >= limits.calls_per_tool),
        ("lab.too_many_refusals", spent.refusals >= limits.refusals),
        (TOO_LONG, too_long(limits, spent.milliseconds)),
    )
    return tuple(code for code, over in found if over)
