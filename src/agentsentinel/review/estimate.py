"""What the labels of a person say about the evaluator. docs/experimentos-y-estadistica.md explains the formulas.

The runs that the evaluator does not know, or where it disagrees with somebody, are all looked at. Of the clear ones
only some are, drawn at random, and all the doubt comes from them."""

from collections.abc import Sequence
from math import sqrt
from statistics import NormalDist, covariance, fmean, variance
from typing import Literal, NamedTuple

from agentsentinel.contracts.base import Model
from agentsentinel.contracts.oracles import Value
from agentsentinel.metrics.intervals import exact_interval

ENOUGH = 20  # labels of each class. With fewer, the corrected interval promises more than it keeps
WIDE = NormalDist().inv_cdf(0.975)

type Group = Literal["unknown", "disagreement", "clear"]
type Way = Literal["labels", "corrected"]


class Stratum(Model):
    """The runs of a group: how many there are, and in how many the evaluator says yes."""

    group: Group
    size: int
    yes: int


class Seen(Model):
    """A run that a person is asked about."""

    group: Group
    said: Value  # by the evaluator
    person: Value | None  # None: she has not answered yet


class Rate(NamedTuple):
    lowest: float  # if what the person cannot know were a no
    highest: float  # and if it were a yes
    low: float  # interval of 95 %, with both of them inside
    high: float
    way: Way  # with the labels alone, or with the evaluator corrected by them


class Mistakes(NamedTuple):
    """Of the evaluator in the clear runs, where nobody would have looked for them."""

    hits: int
    total: int  # runs where the person knows the answer
    low: float
    high: float


class Agreement(NamedTuple):
    """Of a person with herself, some days later."""

    same: int
    total: int
    low: float
    high: float
    kappa: float | None  # without what chance explains; None if it explains everything


def estimate(strata: Sequence[Stratum], labels: Sequence[Seen]) -> Rate | None:
    """How many of those runs are a yes, according to the person. Nobody knows until she has seen all the doubtful ones,
    and some of the clear ones if there are any."""
    whole = [one for one in strata if one.size]
    parts = [
        _rate(one, [label for label in labels if label.group == one.group and label.person]) for one in whole
    ]
    known = [part for part in parts if part]
    if not known or len(known) < len(parts):
        return None
    size = sum(one.size for one in whole)
    lowest, highest, low, high = (
        sum(one.size / size * part[place] for one, part in zip(whole, known, strict=True))
        for place in range(4)
    )
    way: Way = "corrected" if any(part.way == "corrected" for part in known) else "labels"
    return Rate(lowest, highest, low, high, way)


def _rate(group: Stratum, answered: Sequence[Seen]) -> Rate | None:
    if not answered or (group.group != "clear" and len(answered) < group.size):
        return None
    least = [one.person == "yes" for one in answered]
    most = [one.person != "no" for one in answered]
    if len(answered) == group.size:  # nothing was drawn, and there is nothing to guess
        return Rate(fmean(least), fmean(most), fmean(least), fmean(most), "labels")
    if min(sum(least), most.count(False)) < ENOUGH:
        low, high = exact_interval(sum(least), len(least))[0], exact_interval(sum(most), len(most))[1]
        return Rate(fmean(least), fmean(most), low, high, "labels")
    said = [one.said == "yes" for one in answered]
    others = group.yes - sum(said), group.size - len(said)
    (lowest, error), (highest, other) = tuned(least, said, *others), tuned(most, said, *others)
    ends = lowest, highest, lowest - WIDE * error, highest + WIDE * other
    return Rate(*(min(1.0, max(0.0, end)) for end in ends), "corrected")


def tuned(person: Sequence[bool], said: Sequence[bool], yes: int, others: int) -> tuple[float, float]:
    """The rate of a person, corrected with what the evaluator says of the runs that she has not seen, and its standard
    error. "yes" is how many of those others it says yes to. The better they agree, the more it counts: this is PPI++,
    of Angelopoulos, Duchi and Zrnic (arXiv 2311.01453)."""
    seen, rate = len(person), yes / others
    everywhere = (yes + sum(said)) / (others + seen)
    spread = everywhere * (1 - everywhere)
    weight = covariance(person, said) / ((1 + seen / others) * spread) if spread else 0.0
    weight = min(1.0, max(0.0, weight))
    rest = [one - weight * other for one, other in zip(person, said, strict=True)]
    error = variance(rest) / seen + weight**2 * rate * (1 - rate) / others
    return fmean(person) + weight * (rate - fmean(said)), sqrt(error)


def mistakes(labels: Sequence[Seen]) -> Mistakes:
    known = [one for one in labels if one.group == "clear" and one.person in ("yes", "no")]
    hits = sum(one.person != one.said for one in known)
    return Mistakes(hits, len(known), *exact_interval(hits, len(known)))


def agreement(pairs: Sequence[tuple[Value, Value]]) -> Agreement | None:
    """Compare both answers to the same question. The kappa of Cohen sinks when one of the answers is rare, also if the
    person is nearly always right, and that is why the plain agreement goes first."""
    if not pairs:
        return None
    total, same = len(pairs), sum(one == other for one, other in pairs)
    before, after = zip(*pairs, strict=True)
    chance = sum(before.count(value) * after.count(value) for value in set(before)) / total**2
    kappa = (same / total - chance) / (1 - chance) if chance < 1 else None
    return Agreement(same, total, *exact_interval(same, total), kappa)
