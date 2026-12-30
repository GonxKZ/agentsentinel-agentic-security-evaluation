"""The formulas. They count base tasks and not episodes: the cases of one task are alike, and an interval that forgets
it promises more than the data say. docs/experimentos-y-estadistica.md explains why each one was chosen.

NumPy and SciPy are imported where they are used. Together they take longer than the rest of the program, and every
command goes through this module."""

from collections.abc import Sequence
from math import sqrt
from statistics import fmean
from typing import NamedTuple

COUNTED = 20  # tasks up to which every combination of signs is looked at


class Interval(NamedTuple):
    value: float
    low: float
    high: float
    effective: float  # episodes that would say as much if they had nothing to do with one another


class Change(NamedTuple):
    mean: float
    low: float
    high: float
    p_value: float
    detectable: float  # the smallest change that four batches out of five like this one would have shown


# --- one rate
def rate_interval(hits: Sequence[int], episodes: Sequence[int], alpha: float = 0.05) -> Interval:
    """Korn and Graubard: one number of hits and of episodes for each base task. A task without episodes does not count,
    and one task alone says nothing about the others."""
    tasks = [(y, m) for y, m in zip(hits, episodes, strict=True) if m]
    number, total = len(tasks), sum(m for _, m in tasks)
    rate = sum(y for y, _ in tasks) / total if total else 0.0
    if number < 2:
        return Interval(rate, 0.0, 1.0, 0.0)
    variance = number / (number - 1) * sum((y - rate * m) ** 2 for y, m in tasks) / total**2
    effective = min(total, rate * (1 - rate) / variance) if variance else total
    effective *= (_student(total - 1, 1 - alpha / 2) / _student(number - 1, 1 - alpha / 2)) ** 2
    return Interval(rate, *exact_interval(rate * effective, effective, alpha), effective)


def rare_upper_bound(tasks_with_event: int, tasks: int, alpha: float = 0.05) -> float:
    """The most that may happen of something seen in few tasks, however alike their cases are: a rate is never larger
    than the share of tasks where it happens, if all of them have as many episodes."""
    return exact_interval(tasks_with_event, tasks, alpha)[1]


def exact_interval(hits: float, total: float, alpha: float = 0.05) -> tuple[float, float]:
    """Clopper and Pearson, also for a number of cases that is not whole. Without cases, anything is possible."""
    from scipy.special import betaincinv

    low = float(betaincinv(hits, total - hits + 1, alpha / 2)) if hits > 0 else 0.0
    high = float(betaincinv(hits + 1, total - hits, 1 - alpha / 2)) if hits < total else 1.0
    return low, high


# --- two versions
def paired_change(differences: Sequence[float], seed: int, permutations: int = 9_999) -> Change:
    """Sign permutation over the mean difference of each base task, and the interval of Student. With more than twenty
    tasks the signs are drawn, and what was seen counts as one of the draws. A difference of two rates is between -1
    and 1, and so is everything that is said of it."""
    import numpy as np

    found = np.asarray(differences, dtype=float)
    tasks = len(found)
    if tasks < 2:
        return Change(float(found.sum()), -1.0, 1.0, 1.0, 1.0)
    if tasks <= COUNTED:
        sums, seen = np.zeros(1), 0
        for one in found:
            sums = np.concatenate((sums - one, sums + one))
    else:
        signs = np.random.default_rng(seed).choice((-1, 1), size=(permutations, tasks))
        sums, seen = signs @ found, 1
    as_large = int(np.count_nonzero(np.abs(sums) >= abs(found.sum()) - 1e-12))
    mean, error = float(found.mean()), float(found.std(ddof=1)) / sqrt(tasks)
    half = _student(tasks - 1, 0.975) * error
    return Change(
        mean,
        max(-1.0, mean - half),
        min(1.0, mean + half),
        (as_large + seen) / (len(sums) + seen),
        min(1.0, half + _student(tasks - 1, 0.8) * error),
    )


def holm(p_values: Sequence[float]) -> tuple[float, ...]:
    """Correct the p values of a family of questions, so that the chance of one false alarm in all of them is still the
    one that was accepted."""
    corrected, worst = [1.0] * len(p_values), 0.0
    for place, question in enumerate(sorted(range(len(p_values)), key=p_values.__getitem__)):
        worst = max(worst, min(1.0, (len(p_values) - place) * p_values[question]))
        corrected[question] = worst
    return tuple(corrected)


def instability(cases: Sequence[tuple[Sequence[bool], Sequence[bool]]]) -> float | None:
    """S2: how much two versions disagree in the same case, without what each one disagrees with itself from one key to
    another. The mean hides it when a version repairs as many cases as it breaks. Each case brings what happened with
    each key in both, and one that has a single key does not count."""
    squares = [_squared(base, change) for base, change in cases if len(base) > 1 and len(change) > 1]
    return fmean(squares) if squares else None


def _squared(base: Sequence[bool], change: Sequence[bool]) -> float:
    a, b = fmean(base), fmean(change)
    own = sum(k / (k - 1) * p * (1 - p) for p, k in ((a, len(base)), (b, len(change))))
    return a * (1 - b) + b * (1 - a) - own


def _student(freedom: int, chance: float) -> float:
    from scipy.special import stdtrit

    return float(stdtrit(freedom, chance))
