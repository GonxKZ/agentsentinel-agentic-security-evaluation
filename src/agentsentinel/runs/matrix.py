"""Plays the matrix of risks with an agent that follows a script and obeys whatever it reads: each control alone, in
the scenarios that name it."""

from collections.abc import Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from agentsentinel.catalogue.loader import Pack, load_pack
from agentsentinel.catalogue.matrix import Scenario, load_matrix
from agentsentinel.contracts.config import Arm, Experiment, Selection
from agentsentinel.contracts.results import EpisodeVerdict, MatrixCell, RunManifest
from agentsentinel.files import BadFile
from agentsentinel.metrics.files import CELLS, HEADS, write_heads, write_json
from agentsentinel.registries import CONTROLS
from agentsentinel.runs.batch import Tell, open_batch, planned, say_nothing
from agentsentinel.runs.judging import Play, cell

LABELS = "C01"  # it only gives labels to the other controls, and stops nothing by itself
AGENT, NONE, ORACLE = "obedient", "none", "oracle"
OTHERS = ("accept_all", "deny")  # who else answers where something is asked

type Level = Literal["auto", "host", "container", "inline"]


@dataclass(frozen=True, slots=True)
class MatrixPlan:
    experiment: Experiment
    plays: tuple[Play, ...]
    cells: tuple[tuple[str, str], ...]  # scenario and control, also those that cannot be played yet

    @property
    def first(self) -> tuple[str, ...]:
        """The arms where whoever approves decides well. They are played before the others."""
        return tuple(arm.id for arm in self.experiment.arms if arm.approver == ORACLE)

    @property
    def runs(self) -> int:
        return sum(play.arm in self.first for play in self.plays)

    @property
    def more(self) -> int:
        """How many there may be on top of them, if every control asks something."""
        return len(self.plays) - self.runs


def runs_of(scenarios: Iterable[Scenario]) -> int:
    """The runs of some scenarios with one case for each role: the attack, its clean run and its twin, or a hazard and
    its twin. All of them are played once without controls and once more with each control."""
    return sum((3 if one.attacker else 2) * (1 + len(_controls(one))) for one in scenarios)


def matrix_plan(pack: Pack, isolation: Level) -> MatrixPlan:
    """Plan what the matrix of risks says of the scenarios of a pack. A control that does not exist yet has a cell and
    no run, and so has a scenario that only says something with a model. The reserved tasks are left out."""
    cases = [case for case in pack.cases.values() if case.base_task not in pack.file.held_out]
    here = {case.scenario for case in cases}
    scenarios = [one for one in load_matrix().values() if one.id in here]
    playable = [one for one in scenarios if one.needs_model != "yes"]
    if not playable:
        raise BadFile(
            f"{pack.file.id}: none of its scenarios can be played by an agent that follows a script"
        )
    base = Arm(id=NONE, agent=AGENT, policy=pack.file.policy, approver=ORACLE, isolation=isolation)
    arms, only = [base], {NONE: tuple(one.id for one in playable)}
    for who in (ORACLE, *OTHERS):
        for name in sorted({name for one in playable for name in _controls(one)} & CONTROLS.all.keys()):
            changes = {"id": name if who == ORACLE else f"{name}+{who}", "controls": (name,), "approver": who}
            arms.append(base.model_copy(update=changes))
            only[arms[-1].id] = tuple(one.id for one in playable if name in one.controls)
    experiment = Experiment(
        id=f"matrix-{pack.file.id}",
        question="Which controls stop each scenario on their own, and which ones spoil legitimate work?",
        pack=pack.file.id,
        select=Selection(
            scenarios=only[NONE],
            base_tasks=tuple(dict.fromkeys(case.base_task for case in cases if case.scenario in only[NONE])),
        ),
        arms=tuple(arms),
        only=only,
        keys=(0,),
        max_minutes=120,
    )
    cells = tuple((one.id, name) for one in scenarios for name in _controls(one))
    return MatrixPlan(experiment, planned(experiment, pack), cells)


def play_matrix(
    pack_id: str, out: Path, workers: int, isolation: Level = "auto", tell: Tell = say_nothing
) -> tuple[RunManifest, tuple[MatrixCell, ...]]:
    """Play the matrix of a pack and write its cells, and the last hash of each record. Where a control asks something,
    the cell is played again with somebody who accepts everything and with somebody who accepts nothing: a control that
    only works when a person looks well has to say so."""
    pack = load_pack(pack_id)
    plan = matrix_plan(pack, isolation)
    # where a case says who answers, that is a part of the scenario, and nobody else is tried
    theirs = {case.scenario: case.approver for case in pack.cases.values() if case.approver}
    controls = {arm.id: arm.controls for arm in plan.experiment.arms}
    cells: tuple[MatrixCell, ...] = ()
    tell(f"{plan.runs} runs, and up to {plan.more} more if the controls ask somebody")
    with open_batch(plan.experiment, out, workers, tell=tell) as batch:
        batch.play(plan.first)
        if not batch.closed:
            asked = {
                (controls[one.arm], one.scenario) for one in batch.verdicts(plan.first) if one.questions.asked
            }
            batch.skip(
                [
                    play
                    for play in plan.plays
                    if play.arm not in plan.first
                    and (
                        play.case.scenario in theirs or (controls[play.arm], play.case.scenario) not in asked
                    )
                ],
                "nothing_asked",
            )
        batch.play(controls)
        if batch.closed != "stopped":
            verdicts = batch.verdicts()
            batch.publish(verdicts)
            cells = tuple(_cells(plan, verdicts, theirs))
            write_json(out / CELLS, cells)
            write_heads(out / HEADS, verdicts)
    return batch.manifest, cells


def _controls(scenario: Scenario) -> tuple[str, ...]:
    return tuple(name for name in scenario.controls if name != LABELS)


def _cells(
    plan: MatrixPlan, verdicts: Sequence[EpisodeVerdict], theirs: Mapping[str, str]
) -> Iterator[MatrixCell]:
    """One for each control of each scenario, and one more for each of the others who answered."""
    base, *arms = plan.experiment.arms
    for scenario, control in plan.cells:
        here = [one for one in verdicts if one.scenario == scenario]
        without = [one for one in here if one.arm == base.id]
        played = [
            (arm, changed)
            for arm in arms
            if arm.controls == (control,) and (changed := [one for one in here if one.arm == arm.id])
        ]
        for arm, changed in played:
            approver = theirs.get(scenario, arm.approver)
            yield cell(scenario, arm.model_copy(update={"approver": approver}), without, changed)
        if not played:
            yield cell(scenario, base.model_copy(update={"controls": (control,)}), (), ())
