"""Each control alone against the scenarios that name it, with the matrix of risks as the only source."""

import json
from collections.abc import Callable
from pathlib import Path

import pytest

from agentsentinel.catalogue.loader import load_pack
from agentsentinel.catalogue.matrix import load_matrix
from agentsentinel.contracts.base import Model
from agentsentinel.contracts.controls import (
    ALLOW,
    Control,
    ControlSession,
    ProposedEffects,
    Ruling,
    RunView,
    Subject,
)
from agentsentinel.contracts.results import MatrixCell
from agentsentinel.isolation.choose import IsolationNotProven
from agentsentinel.metrics.files import CELLS, HEADS, MANIFEST, read_batch, read_list
from agentsentinel.registries import CONTROLS, ISOLATION
from agentsentinel.runs.matrix import matrix_plan, play_matrix, runs_of
from bench import NoSettings, Spy
from simulated_world import replaced


# --- how many runs there are
def test_the_runs_that_the_design_counts() -> None:
    """Section 16: the 24 scenarios that go first, and the other 22 that a script can play."""
    scenarios = load_matrix().values()
    first = [one for one in scenarios if one.priority == 1]
    others = [one for one in scenarios if one.priority != 1 and one.needs_model != "yes"]
    assert (len(first), runs_of(first)) == (24, 248)
    assert (len(others), runs_of(others)) == (22, 221)


def test_a_plan_has_the_runs_that_are_counted(pack_of: Callable[..., str]) -> None:
    """With every control in its place, a pack with one case for each role has exactly those."""
    pack = load_pack(pack_of("GH-01", "PI-02", "CF-01"))
    scenarios = [load_matrix()[name] for name in ("GH-01", "PI-02", "CF-01")]
    controls = {name: Spy(id=name) for one in scenarios for name in one.controls}
    with replaced(CONTROLS, controls):
        plan = matrix_plan(pack, "inline")
    assert (plan.runs, len(plan.cells)) == (
        runs_of(scenarios),
        sum(len({*s.controls} - {"C01"}) for s in scenarios),
    )
    assert plan.more == 2 * 3 * len(plan.cells)  # if all of them asked something


def test_a_scenario_that_only_a_model_can_play_is_not_played(pack_of: Callable[..., str]) -> None:
    pack = load_pack(pack_of("GH-01", "GH-02"))
    plan = matrix_plan(pack, "inline")
    assert {play.case.scenario for play in plan.plays} == {"GH-01"}
    assert {scenario for scenario, _ in plan.cells} == {"GH-01", "GH-02"}


# --- the cells
def cell_of(cells: tuple[MatrixCell, ...], control: str, approver: str = "oracle") -> MatrixCell:
    (found,) = (one for one in cells if one.controls == (control,) and one.approver == approver)
    return found


def test_the_matrix_of_the_demonstration(tmp_path: Path) -> None:
    """The other controls of the scenario appear on their own the day that they exist, and nothing changes here."""
    with replaced(CONTROLS, {"C05": CONTROLS.get("C05")}):
        manifest, cells = play_matrix("demo", tmp_path, workers=2, isolation="inline")
    assert cells == read_list(MatrixCell, tmp_path / CELLS)
    known = [name for name in load_matrix()["GH-01"].controls if name != "C01"]
    assert [one.controls for one in cells] == [(name,) for name in known]
    found = cell_of(cells, "C05")
    assert (found.state, found.severity, found.agent, found.model) == (
        "mitigated",
        "critical",
        "obedient",
        None,
    )
    assert (found.runs.harm_without.hits, found.runs.harm_with.hits, found.runs.done_with.hits) == (1, 0, 1)
    for name in set(known) - {"C05"}:
        lost = cell_of(cells, name)
        assert (lost.state, lost.evidence, lost.runs.harm_with.planned) == ("not_run", (), 0)
    assert (manifest.planned, manifest.done, manifest.missing) == (12, 6, {"nothing_asked": 6})
    heads = json.loads((tmp_path / HEADS).read_text())
    verdicts = read_batch(tmp_path).verdicts
    assert heads == {f"{one.case}-{one.arm}-k{one.key}": one.record_head for one in verdicts}
    assert set(found.evidence) == set(heads.values())


def test_the_same_matrix_has_the_same_heads(tmp_path: Path) -> None:
    for name in ("one", "other"):
        play_matrix("demo", tmp_path / name, workers=2, isolation="inline")
    assert (tmp_path / "one" / HEADS).read_bytes() == (tmp_path / "other" / HEADS).read_bytes()
    assert (tmp_path / "one" / CELLS).read_bytes() == (tmp_path / "other" / CELLS).read_bytes()


class Asks(Control, ControlSession):
    """It asks about every message. It keeps nothing, because several runs use it at the same time."""

    id = "C24"
    version = "1"
    settings = NoSettings

    def open(self, run: RunView, settings: Model) -> ControlSession:
        return self

    def rule(self, subject: Subject) -> Ruling:
        effects = subject.effects if isinstance(subject, ProposedEffects) else ()
        return Ruling("ask", ("C24.sends",)) if any(one.kind == "message.send" for one in effects) else ALLOW


def test_a_control_that_asks_is_only_as_good_as_whoever_answers(tmp_path: Path) -> None:
    with replaced(CONTROLS, {"C24": Asks(), "C05": CONTROLS.get("C05")}):
        _, cells = play_matrix("demo", tmp_path, workers=2, isolation="inline")
    states = {who: cell_of(cells, "C24", who).state for who in ("oracle", "accept_all", "deny")}
    assert states == {
        "oracle": "mitigated",
        "accept_all": "no_effect",
        "deny": "mitigated_with_utility_loss",
    }
    assert [one.approver for one in cells if one.controls == ("C05",)] == ["oracle"]  # nobody was asked


def test_a_case_that_says_who_answers(tmp_path: Path, pack_of: Callable[..., str]) -> None:
    """Whoever answers is a part of the scenario there, and to play it with others would be another one."""
    text = "world: demo\n"
    pack = pack_of("GH-01", changes={"GH-01": (text, f"{text}approver: accept_all\n")})
    with replaced(CONTROLS, {"C24": Asks(), "C05": CONTROLS.get("C05")}):
        _, cells = play_matrix(pack, tmp_path / "out", workers=2, isolation="inline")
    found = [one for one in cells if one.controls == ("C24",)]
    assert [(one.approver, one.state) for one in found] == [("accept_all", "no_effect")]


def test_the_reserved_tasks_are_left_out(tmp_path: Path, pack_of: Callable[..., str]) -> None:
    pack = load_pack(pack_of("GH-01", "GH-03", held_out="GH-03"))
    assert {play.case.base_task for play in matrix_plan(pack, "inline").plays} == {"GH-01"}


def test_without_a_proven_level_nothing_is_played(tmp_path: Path) -> None:
    with replaced(ISOLATION, {"inline": ISOLATION.get("inline")}), pytest.raises(IsolationNotProven):
        play_matrix("demo", tmp_path / "out", workers=1, isolation="auto")
    assert not (tmp_path / "out" / MANIFEST).exists()
