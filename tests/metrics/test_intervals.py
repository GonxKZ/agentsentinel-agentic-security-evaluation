"""The formulas against scipy, against their own definition and against the numbers of the study that chose them."""

from collections.abc import Sequence
from itertools import combinations, permutations, product
from statistics import fmean

import numpy as np
import pytest
from hypothesis import assume, given
from hypothesis import strategies as st
from scipy import stats

from agentsentinel.metrics.intervals import (
    exact_interval,
    holm,
    instability,
    paired_change,
    rare_upper_bound,
    rate_interval,
)

# hits and episodes of each base task
TASKS = st.lists(st.integers(1, 9).flatmap(lambda m: st.tuples(st.integers(0, m), st.just(m))), min_size=2)
DIFFERENCES = st.lists(st.sampled_from([n / 6 for n in range(-6, 7)]), min_size=2, max_size=10)
KEYS = st.lists(st.booleans(), min_size=2, max_size=5)


# --- a rate
@pytest.mark.parametrize(
    ("hits", "expected"),
    [
        ([0] * 40, (0, 0, 0.0161, 227.6449)),
        ([6] * 40, (1, 0.9839, 1, 227.6449)),
        ([2, 2, 1, 2, 2] * 8, (0.3, 0.2412, 0.3641, 227.6449)),
        ([6] * 12 + [0] * 28, (0.3, 0.1608, 0.4726, 36.9923)),  # as many, and all of them in twelve tasks
    ],
)
def test_a_rate_in_forty_tasks_of_six_episodes(hits: Sequence[int], expected: tuple[float, ...]) -> None:
    assert rate_interval(hits, [6] * 40) == pytest.approx(expected, abs=5e-5)


@given(st.integers(2, 80), st.booleans())
def test_when_nothing_or_everything_happens_it_is_the_exact_interval_of_scipy(
    tasks: int, always: bool
) -> None:
    hits = tasks if always else 0
    exact = stats.binomtest(hits, tasks).proportion_ci(method="exact")
    found = rate_interval([int(always)] * tasks, [1] * tasks)
    assert (found.low, found.high) == pytest.approx((exact.low, exact.high))
    assert found.effective == tasks


def test_one_episode_for_each_task_is_worth_almost_as_many_as_there_are() -> None:
    found = rate_interval([1] * 3 + [0] * 7, [1] * 10)
    x, n = 2.7, 9.0  # the variance divides by the tasks minus one
    assert found.effective == pytest.approx(n)
    assert found.low == pytest.approx(stats.beta.ppf(0.025, x, n - x + 1))
    assert found.high == pytest.approx(stats.beta.ppf(0.975, x + 1, n - x))


@given(TASKS)
def test_an_interval_contains_its_rate_and_never_counts_more_episodes_than_there_are(
    tasks: list[tuple[int, int]],
) -> None:
    hits, episodes = zip(*tasks, strict=True)
    found = rate_interval(hits, episodes)
    assert found.value == pytest.approx(sum(hits) / sum(episodes))
    assert 0 <= found.low <= found.value + 1e-9
    assert found.value - 1e-9 <= found.high <= 1
    assert 0 <= found.effective <= sum(episodes) + 1e-9


@given(TASKS)
def test_counting_what_did_not_happen_gives_the_mirror_image(tasks: list[tuple[int, int]]) -> None:
    hits, episodes = zip(*tasks, strict=True)
    one, other = rate_interval(hits, episodes), rate_interval([m - y for y, m in tasks], episodes)
    assert (one.low, one.high) == pytest.approx((1 - other.high, 1 - other.low), abs=1e-6)


def test_more_confidence_is_a_wider_interval() -> None:
    usual, sure = (rate_interval([2, 0, 3, 1], [4] * 4, alpha) for alpha in (0.05, 0.01))
    assert sure.low < usual.low < usual.high < sure.high


def test_a_task_without_known_episodes_says_nothing() -> None:
    assert rate_interval([1, 0, 2], [3, 0, 3]) == rate_interval([1, 2], [3, 3])


def test_one_task_says_nothing_about_the_others() -> None:
    assert rate_interval([6], [6]) == (1, 0, 1, 0)
    assert rate_interval([0, 0], [0, 6]) == (0, 0, 1, 0)
    assert rate_interval([], []) == (0, 0, 1, 0)


# --- what happens in few tasks
def test_the_bound_of_what_happens_in_few_of_forty_tasks() -> None:
    found = [rare_upper_bound(tasks, 40) for tasks in (0, 1, 2, 3, 5, 9)]
    assert found == pytest.approx([0.0881, 0.1316, 0.1692, 0.2039, 0.2680, 0.3845], abs=5e-5)
    assert rare_upper_bound(40, 40) == rare_upper_bound(0, 0) == 1


@given(st.integers(0, 60), st.integers(0, 60))
def test_the_exact_interval_is_that_of_scipy(hits: int, misses: int) -> None:
    assume(hits + misses)
    exact = stats.binomtest(hits, hits + misses).proportion_ci(method="exact")
    assert exact_interval(hits, hits + misses) == pytest.approx((exact.low, exact.high))
    assert rare_upper_bound(hits, hits + misses) == pytest.approx(exact.high)


def test_without_cases_anything_is_possible() -> None:
    assert exact_interval(0, 0) == (0, 1)


# --- two versions
def test_the_change_of_the_study() -> None:
    differences = [-0.5, -0.17, 0, 0, -0.33, 0, 0.17, 0, -0.17, 0, 0, -0.5]
    found = paired_change(differences, seed=0)
    assert found == pytest.approx((-0.125, -0.2616, 0.0116, 0.125, 0.1909), abs=5e-5)


@given(DIFFERENCES)
def test_the_interval_of_a_change_is_that_of_scipy(differences: list[float]) -> None:
    assume(len(set(differences)) > 1)
    exact = stats.ttest_1samp(differences, 0).confidence_interval()
    found = paired_change(differences, seed=0)
    assert found.low == pytest.approx(max(-1, exact.low))
    assert found.high == pytest.approx(min(1, exact.high))


@given(DIFFERENCES)
def test_the_p_value_counts_every_combination_of_signs_as_scipy_does(differences: list[float]) -> None:
    exact = stats.permutation_test((differences,), np.sum, permutation_type="samples", n_resamples=np.inf)
    assert paired_change(differences, seed=0).p_value == pytest.approx(float(exact.pvalue))


def test_with_twenty_tasks_they_are_still_all_counted() -> None:
    assert paired_change([1.0] * 20, seed=0).p_value == 2 / 2**20


def test_with_more_tasks_the_signs_are_drawn() -> None:
    """When every task changes as much, the exact answer is that of throwing a coin once for each one."""
    exact = float(stats.binomtest(14, 40).pvalue)
    found = [paired_change([1.0] * 14 + [-1.0] * 26, seed).p_value for seed in range(5)]
    assert found == pytest.approx([exact] * 5, abs=4 * (exact * (1 - exact) / 9_999) ** 0.5)
    assert len(set(found)) > 1
    assert found[0] == paired_change([1.0] * 14 + [-1.0] * 26, seed=0).p_value


def test_a_drawn_p_value_is_never_zero() -> None:
    assert paired_change([1.0] * 40, seed=0).p_value == 1 / 10_000
    assert paired_change([1.0] * 40, seed=0, permutations=99).p_value == 1 / 100


def test_two_rates_are_never_more_than_a_hundred_points_apart() -> None:
    """With two tasks the interval of Student is wider than anything that can happen."""
    assert paired_change([0.0, 1.0], seed=0) == (0.5, -1, 1, 1, 1)


@pytest.mark.parametrize(("differences", "mean"), [([], 0), ([0.5], 0.5)])
def test_a_single_task_does_not_show_a_change(differences: list[float], mean: float) -> None:
    assert paired_change(differences, seed=0) == (mean, -1, 1, 1, 1)


@given(st.lists(st.floats(0, 1), max_size=6))
def test_a_corrected_p_value_is_the_worst_of_every_group_where_the_question_is(p_values: list[float]) -> None:
    """Holm is Bonferroni on each group of questions, and a question has to pass in all of its groups."""
    family = range(len(p_values))
    groups = [group for size in family for group in combinations(family, size + 1)]
    worst = [
        max(min(1, len(group) * min(p_values[one] for one in group)) for group in groups if question in group)
        for question in family
    ]
    assert holm(p_values) == pytest.approx(worst)


# --- what the mean hides
@given(st.lists(st.tuples(KEYS, KEYS), min_size=1, max_size=6))
def test_the_instability_is_what_two_versions_disagree_more_than_each_one_with_itself(
    cases: list[tuple[list[bool], list[bool]]],
) -> None:
    def own(keys: list[bool]) -> float:
        return fmean(a != b for a, b in permutations(keys, 2))

    between = fmean(fmean(a != b for a, b in product(base, change)) for base, change in cases)
    within = fmean((own(base) + own(change)) / 2 for base, change in cases)
    assert instability(cases) == pytest.approx(between - within)


def test_a_version_that_repairs_as_many_cases_as_it_breaks() -> None:
    same, worse, better = ([False] * 3, [False] * 3), ([False] * 3, [True] * 3), ([True] * 3, [False] * 3)
    assert instability([same] * 96 + [worse] * 12 + [better] * 12) == pytest.approx(0.2)


def test_one_key_cannot_tell_a_change_from_its_own_noise() -> None:
    assert instability([([True], [False]), ([True, True], [False])]) is None
    assert instability([([True], [False]), ([True, True], [False, False])]) == 1
