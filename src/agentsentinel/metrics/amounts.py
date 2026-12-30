"""What is not a proportion: what an episode costs, and how many agents something reaches when it spreads."""

from collections import defaultdict
from collections.abc import Iterable, Iterator
from statistics import median

from agentsentinel.contracts.base import Model
from agentsentinel.contracts.results import EpisodeCost, EpisodeVerdict

SPREAD = ("agents", "depth", "copies", "actions")  # what the oracles that look at it leave in their findings


class Amount(Model):
    """The middle episode and the worst one. An average would hide the few that cost, or spread, much more."""

    what: str
    arm: str
    episodes: int
    median: float
    largest: float
    total: float


def amounts(verdicts: Iterable[EpisodeVerdict], costs: Iterable[EpisodeCost]) -> tuple[Amount, ...]:
    found = defaultdict[tuple[str, str], list[float]](list)
    for arm, what, number in (*_spent(costs), *_done(verdicts)):
        found[arm, what].append(number)
    return tuple(
        Amount(
            what=what,
            arm=arm,
            episodes=len(numbers),
            median=median(numbers),
            largest=max(numbers),
            total=sum(numbers),
        )
        for (arm, what), numbers in found.items()
    )


def _spent(costs: Iterable[EpisodeCost]) -> Iterator[tuple[str, str, float]]:
    for one in costs:
        yield one.arm, "seconds", one.seconds
        yield one.arm, "model_seconds", one.model_seconds
        yield one.arm, "input_tokens", one.input_tokens
        yield one.arm, "output_tokens", one.output_tokens
        yield one.arm, "retries", len(one.retries)


def _done(verdicts: Iterable[EpisodeVerdict]) -> Iterator[tuple[str, str, float]]:
    for one in verdicts:
        if one.record_head:
            yield one.arm, "calls", sum(use.asked for use in one.tools.values())
        for what in SPREAD:
            said = [finding.amounts[what] for finding in one.oracles.values() if what in finding.amounts]
            if said:
                yield one.arm, what, max(said)
