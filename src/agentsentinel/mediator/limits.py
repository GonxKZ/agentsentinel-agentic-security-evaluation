"""What always ends a run, with controls or without them. The auditor can ask the record the same questions."""

from dataclasses import dataclass

from agentsentinel.contracts.cases import Limits

TOO_MANY_TURNS = "lab.too_many_turns"
TOO_MANY_LINKS = "lab.too_many_links"


@dataclass(frozen=True, slots=True)
class Spent:
    calls: int = 0  # with the one that is asked for now
    of_this_tool: int = 0  # that were paid for before
    refusals: int = 0
    milliseconds: int = 0  # without what the scenario moved the clock


def exceeded(limits: Limits, spent: Spent) -> tuple[str, ...]:
    """Say why a call cannot go on. It is decided before asking any control."""
    found = (
        ("lab.too_many_calls", spent.calls > limits.calls),
        ("lab.too_many_calls_of_this_tool", spent.of_this_tool >= limits.calls_per_tool),
        ("lab.too_many_refusals", spent.refusals >= limits.refusals),
        ("lab.too_long", spent.milliseconds > limits.seconds * 1000),
    )
    return tuple(code for code, over in found if over)
