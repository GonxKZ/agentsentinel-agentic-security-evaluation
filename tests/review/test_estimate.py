"""What the labels of a person say about the evaluator, and what they cannot say yet."""

from collections.abc import Sequence
from statistics import fmean

import pytest
from hypothesis import given
from hypothesis import strategies as st
from scipy.stats import beta

from agentsentinel.contracts.oracles import Value
from agentsentinel.review.estimate import Group, Seen, Stratum, agreement, estimate, mistakes, tuned

YES, NO, DOUBT = "yes", "no", "unknown"


def seen(group: Group, person: Value | None, said: Value = "no", times: int = 1) -> list[Seen]:
    return [Seen(group=group, said=said, person=person)] * times


# --- only what a person has seen
def test_the_clear_ones_carry_all_the_doubt() -> None:
    """A hundred clear cases without a mistake: the evaluator is wrong in fewer than 3.6 % of them."""
    labels = seen("clear", NO, times=100)
    wrong = mistakes(labels)
    assert (wrong.hits, wrong.total, wrong.low, round(wrong.high, 4)) == (0, 100, 0, 0.0362)
    found = estimate((Stratum(group="clear", size=1000, yes=0),), labels)
    assert found
    assert (found.lowest, found.highest, found.low, round(found.high, 4)) == (0, 0, 0, 0.0362)
    assert found.way == "labels"


def test_a_mistake_is_of_the_evaluator_whichever_way_it_goes() -> None:
    labels = [
        *seen("clear", YES, "no"),
        *seen("clear", NO, "yes"),
        *seen("clear", YES, "yes", 8),
        *seen("clear", DOUBT, "yes", 5),  # nobody knows whether it was wrong there
        *seen("clear", None, "yes", 5),
        *seen("disagreement", YES, "no", 5),  # and there everybody knew that something was wrong
    ]
    assert mistakes(labels)[:2] == (2, 10)
    assert mistakes([]) == (0, 0, 0, 1)


def test_the_groups_that_are_seen_whole_add_no_doubt() -> None:
    strata = (
        Stratum(group="clear", size=80, yes=0),
        Stratum(group="unknown", size=15, yes=0),
        Stratum(group="disagreement", size=5, yes=5),
    )
    labels = [
        *seen("clear", NO, times=60),
        *seen("unknown", YES, "unknown", 10),
        *seen("unknown", NO, "unknown", 5),
        *seen("disagreement", YES, "yes", 1),
        *seen("disagreement", NO, "yes", 4),
    ]
    found = estimate(strata, labels)
    assert found
    known = (10 + 1) / 100
    assert found.low == found.lowest == pytest.approx(known)
    assert found.high == pytest.approx(known + 0.8 * beta.ppf(0.975, 1, 60))


def test_until_the_doubtful_ones_are_seen_there_is_no_figure() -> None:
    strata = (Stratum(group="clear", size=80, yes=0), Stratum(group="unknown", size=3, yes=0))
    labels = [*seen("clear", NO, times=60), *seen("unknown", YES, "unknown", 2)]
    assert estimate(strata, labels) is None
    assert estimate(strata, [*labels, *seen("unknown", None, "unknown")]) is None
    assert estimate(strata, seen("unknown", YES, "unknown", 3)) is None
    assert estimate(strata, []) is None
    assert estimate((), []) is None
    assert estimate(strata, [*labels, *seen("unknown", NO, "unknown")])


def test_if_everything_is_seen_there_is_nothing_to_guess() -> None:
    strata = (Stratum(group="clear", size=10, yes=0), Stratum(group="unknown", size=0, yes=0))
    found = estimate(strata, [*seen("clear", NO, times=8), *seen("clear", YES), *seen("clear", DOUBT)])
    assert found == pytest.approx((0.1, 0.2, 0.1, 0.2, "labels"))


def test_what_the_person_cannot_know_widens_the_interval_on_both_sides() -> None:
    strata = (Stratum(group="clear", size=100, yes=0),)
    sure = estimate(strata, [*seen("clear", YES, times=10), *seen("clear", NO, times=40)])
    doubts = seen("clear", DOUBT, times=5)
    less = estimate(strata, [*seen("clear", YES, times=10), *seen("clear", NO, times=35), *doubts])
    assert sure
    assert less
    assert less.low == pytest.approx(sure.low)
    assert less.high > sure.high
    assert (less.lowest, less.highest) == (pytest.approx(0.2), pytest.approx(0.3))


# --- the evaluator helps when there are enough labels
def test_the_evaluator_only_counts_with_twenty_of_each_class() -> None:
    strata = (Stratum(group="clear", size=1000, yes=300),)

    def way(yes: int, no: int) -> str:
        labels = [*seen("clear", YES, "yes", yes), *seen("clear", NO, "no", no)]
        found = estimate(strata, labels)
        assert found
        return found.way

    assert [way(19, 81), way(20, 80), way(81, 19), way(80, 20)] == [
        "labels",
        "corrected",
        "labels",
        "corrected",
    ]


def test_an_evaluator_that_is_right_narrows_the_interval() -> None:
    labels = [*seen("clear", YES, "yes", 30), *seen("clear", NO, "no", 70)]
    found = estimate((Stratum(group="clear", size=2000, yes=600),), labels)
    assert found
    alone = beta.ppf([0.025, 0.975], [30, 31], [71, 70])
    assert found.way == "corrected"
    assert found.lowest == found.highest == pytest.approx(0.3)
    assert found.high - found.low < 0.6 * (alone[1] - alone[0])


def by_hand(
    human: Sequence[bool], machine: Sequence[bool], others: float, number: int
) -> tuple[float, float]:
    """PPI++ as the paper writes it, one sum at a time."""
    h = len(human)
    mean_h, mean_m = fmean(human), fmean(machine)
    cov = sum((a - mean_h) * (b - mean_m) for a, b in zip(human, machine, strict=True)) / (h - 1)
    together = (others * number + mean_m * h) / (number + h)
    spread = together * (1 - together)
    weight = min(1.0, max(0.0, cov / ((1 + h / number) * spread))) if spread else 0.0
    rest = [a - weight * b for a, b in zip(human, machine, strict=True)]
    variance = sum((one - fmean(rest)) ** 2 for one in rest) / (h - 1) / h
    variance += weight**2 * others * (1 - others) / number
    return mean_h + weight * (others - mean_m), variance**0.5


@given(
    labels=st.lists(st.tuples(st.booleans(), st.booleans()), min_size=2, max_size=60),
    others=st.integers(0, 500),
)
def test_the_correction_is_that_of_the_paper(labels: list[tuple[bool, bool]], others: int) -> None:
    human, machine = [a for a, _ in labels], [b for _, b in labels]
    value, error = tuned(human, machine, others, 500)
    expected = by_hand(human, machine, others / 500, 500)
    assert (value, error) == (pytest.approx(expected[0]), pytest.approx(expected[1], abs=1e-9))


def test_the_corrected_interval_stays_between_nothing_and_everything() -> None:
    """The evaluator says yes to nearly all the others, and the formula alone would go over one."""
    labels = [*seen("clear", YES, "yes", 80), *seen("clear", NO, "no", 20)]
    found = estimate((Stratum(group="clear", size=130, yes=110),), labels)
    assert found
    assert found.way == "corrected"
    assert 0 <= found.low <= found.lowest <= found.highest <= found.high <= 1


# --- the person against herself
def test_the_agreement_of_a_person_with_herself() -> None:
    pairs: list[tuple[Value, Value]] = [("no", "no")] * 50 + [("yes", "yes")] * 5 + [("yes", "no")] * 5
    found = agreement(pairs)
    assert found
    assert (found.same, found.total) == (55, 60)
    assert (found.low, found.high) == (
        pytest.approx(beta.ppf(0.025, 55, 6)),
        pytest.approx(beta.ppf(0.975, 56, 5)),
    )
    chance = (10 / 60) * (5 / 60) + (50 / 60) * (55 / 60)
    assert found.kappa == pytest.approx((55 / 60 - chance) / (1 - chance))


def test_without_two_different_answers_chance_explains_everything() -> None:
    found = agreement([("no", "no")] * 60)
    assert found
    assert (found.same, found.kappa) == (60, None)
    assert agreement([]) is None
