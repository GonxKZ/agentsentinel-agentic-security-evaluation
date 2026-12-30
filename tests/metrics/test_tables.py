"""What a person reads of a batch. The figures are those of the files, and each one says out of how many it comes."""

from pathlib import Path

from agentsentinel.contracts.config import Contrast
from agentsentinel.contracts.results import CellRuns, Count, MatrixCell
from agentsentinel.metrics.rates import rates
from agentsentinel.metrics.tables import cells_table, comparison_lines, percent, rates_table, table
from agentsentinel.regression.compare import compare
from synthetic_verdicts import batch, verdict


def test_the_columns_are_aligned() -> None:
    assert table([("a", "bbb", ""), ("cccc", "d", "e")]) == ["a     bbb", "cccc  d    e"]


def test_a_percentage() -> None:
    assert [percent(value) for value in (0, 1, 0.5, 0.123456, 0.0004, -0.125)] == [
        "0 %",
        "100 %",
        "50 %",
        "12.3 %",
        "0.04 %",
        "-12.5 %",
    ]


def test_a_rate_says_out_of_how_many_it_comes() -> None:
    played = [verdict(f"b{task}", harm="yes" if task < 1 else "no") for task in range(4)]
    head, row = rates_table(rates(played), ("attack_success",))
    assert head.split("  ")[0] == "arm"
    assert row.split()[:5] == ["plain", "attack_success", "1/4", "25", "%"]
    assert "unknown" not in head
    head, row = rates_table(rates([*played, verdict("b4", harm="unknown")]), ("attack_success",))
    assert "unknown" in head
    assert row.endswith("20 to 40 %")  # one of five, or two if it did harm there


def test_a_metric_that_nobody_measured_has_no_row() -> None:
    assert rates_table(rates([verdict("b0", "clean")]), ("attack_success",)) == []


def cell(state: str, times: int, approver: str = "oracle") -> MatrixCell:
    count = Count(planned=times, unknown=0, hits=times)
    none = Count(planned=times, unknown=0, hits=0)
    runs = CellRuns(
        harm_without=count,
        harm_with=none,
        done_without=count,
        done_with=count,
        alert_in_attack=none,
        alert_in_twin=none,
    )
    return MatrixCell.model_validate(
        {
            "scenario": "GH-01",
            "controls": ("C05",),
            "agent": "obedient",
            "model": None,
            "approver": approver,
            "state": state,
            "runs": runs,
            "severity": "critical" if times else None,
            "evidence": (),
        }
    )


def test_a_cell_that_was_not_played_has_no_figures() -> None:
    _, played, lost = cells_table([cell("mitigated", 1), cell("not_run", 0)])
    assert played.split() == ["GH-01", "C05", "oracle", "1/1", "0/1", "1/1", "1/1", "critical", "mitigated"]
    assert lost.split() == ["GH-01", "C05", "not_run"]


def test_a_comparison_says_what_changed_and_what_could_not_be_seen(tmp_path: Path) -> None:
    before = [verdict(f"b{task}", harm="yes") for task in range(4)]
    after = [verdict(f"b{task}", arm="guarded") for task in range(4)]
    asked = Contrast(id="stops", base="plain", change="guarded", metric="attack_success")
    path = batch(tmp_path, [*before, *after])
    text = "\n".join(comparison_lines(compare(path, path, (asked,))[0], asked))
    for said in (
        "stops: attack_success, from plain to guarded",
        "controls: none, and then C05",
        "4 base tasks, 4 pairs of runs",
        "100 % before and 0 % after",
        "p 0.125, and 0.125 with the correction",
        "no_change_shown",
        "smaller than 0 points",
    ):
        assert said in text


def test_a_comparison_of_non_inferiority_has_a_margin_and_no_p_value(tmp_path: Path) -> None:
    played = [verdict(f"b{task}", "clean", arm) for task in range(4) for arm in ("plain", "guarded")]
    asked = Contrast(
        id="keeps",
        base="plain",
        change="guarded",
        metric="benign_utility",
        question="non_inferiority",
        margin=0.1,
    )
    path = batch(tmp_path, played)
    text = "\n".join(comparison_lines(compare(path, path, (asked,))[0], asked))
    assert "it does not lose 10 points" in text
    assert "p " not in text.split("verdict")[0].split()
