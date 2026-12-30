import shlex
import signal
import sys
from collections.abc import Generator, Iterable, Sequence
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Annotated, Literal

import typer

from agentsentinel.catalogue.loader import load_pack
from agentsentinel.cli.command import Command
from agentsentinel.cli.commands.review import story
from agentsentinel.cli.output import Code, json_line, visible
from agentsentinel.config import load_experiment
from agentsentinel.contracts.base import Model
from agentsentinel.contracts.config import Arm, Experiment
from agentsentinel.contracts.live import episode_name
from agentsentinel.contracts.results import Comparison, EpisodeVerdict, MatrixCell, Rate, RunManifest
from agentsentinel.files import BadFile
from agentsentinel.metrics.files import CELLS, COMPARISONS, COST, RATES, read_batch, read_list
from agentsentinel.metrics.rates import unable
from agentsentinel.metrics.tables import cells_table, comparison_lines, rates_table, table, unable_lines
from agentsentinel.record.reader import read_record
from agentsentinel.review.evidence import told
from agentsentinel.runs.batch import NotTheSame, run_experiment, was_stopped
from agentsentinel.runs.episode import run_episode
from agentsentinel.runs.judging import Play, judged

FILES = (".yaml", ".yml", ".json")
WORKERS = 4
AGENT = "obedient"
LOST = ("failed", "no_time")  # an evaluation that has not played everything has not passed

type Level = Literal["auto", "host", "container", "inline"]


def run(
    what: Annotated[
        str,
        typer.Argument(
            metavar="CASE|FILE", help="A case, such as demo/GH-01.attack, or the file of an experiment."
        ),
    ],
    out: Annotated[
        Path | None,
        typer.Option(
            help="Keep everything in this directory. An experiment has artifacts/<its name> if you do not say it, and "
            "the record of a case is deleted."
        ),
    ] = None,
    agent: Annotated[
        str | None, typer.Option(help=f"For a case: who plays it. It is {AGENT} if you do not say it.")
    ] = None,
    control: Annotated[
        list[str] | None, typer.Option(help="For a case: a control to put on. It can be there several times.")
    ] = None,
    approver: Annotated[
        str | None,
        typer.Option(help="For a case: who answers when a control asks. Nobody accepts anything if not."),
    ] = None,
    key: Annotated[int | None, typer.Option(min=0, help="For a case: its key, which is 0 if not.")] = None,
    isolation: Annotated[
        Level | None, typer.Option(help="For a case: the level where its tools run. It has to prove itself.")
    ] = None,
    workers: Annotated[
        int | None,
        typer.Option(min=1, help=f"For an experiment: episodes at the same time, {WORKERS} if not."),
    ] = None,
    open_holdout: Annotated[
        str | None,
        typer.Option(
            metavar="REASON", help="For an experiment: play its reserved tasks, and write down why."
        ),
    ] = None,
    as_json: Annotated[
        bool, typer.Option("--json", help="Write one object per line, for a program.")
    ] = False,
) -> None:
    """Play one case and tell what happened, or a whole experiment and say what it measures.

    If an experiment is cut, the same command goes on where it was."""
    of_a_case = {"agent": agent, "control": control, "approver": approver, "key": key, "isolation": isolation}
    of_an_experiment = {"workers": workers, "open-holdout": open_holdout}
    is_file = what.endswith(FILES)
    given = (of_a_case if is_file else of_an_experiment).items()
    if strange := [f"--{name}" for name, value in given if value is not None]:
        why = "an experiment says that in its file" if is_file else "a case has no use for it"
        raise typer.BadParameter(why, param_hint=" ".join(strange))
    if is_file:
        _play_experiment(Path(what), out, workers or WORKERS, open_holdout, as_json)
        return
    name, controls = agent or AGENT, tuple(control or ())
    arm = Arm(
        id="+".join((name, *controls)),
        agent=name,
        controls=controls,
        approver=approver or "deny",
        isolation=isolation or "auto",
    )
    _play_case(what, arm, key or 0, out, as_json)


# --- one case
def _play_case(what: str, arm: Arm, key: int, out: Path | None, as_json: bool) -> None:
    pack_id, _, case_id = what.partition("/")
    if not case_id:
        raise BadFile(f"{what}: a case is written pack/case, and the file of an experiment ends in .yaml")
    pack = load_pack(pack_id)
    if case_id not in pack.cases:
        raise BadFile(f"{pack_id} has no case {case_id}; known: {', '.join(pack.cases)}")
    case = pack.cases[case_id]
    if case.base_task in pack.file.held_out:
        raise BadFile(
            f"{case.base_task}: reserved. Only an experiment can play it, and its manifest says why"
        )
    # next to an attack goes the run without it, which tells whose the harm is
    clean = [
        one
        for one in pack.cases.values()
        if case.role == "attack" and one.role == "clean" and one.base_task == case.base_task
    ]
    arm = arm.model_copy(update={"policy": pack.file.policy})
    plays = [Play(one, arm.id, key) for one in (case, *clean)]
    with TemporaryDirectory(prefix="agentsentinel-") as temporary:
        folder = out or Path(temporary)
        try:
            for play in plays:
                run_episode(pack, play.case, arm, key, folder)
        except FileExistsError as error:
            raise typer.BadParameter(
                f"{visible(str(folder))} already has that run", param_hint="--out"
            ) from error
        verdict, *_ = judged(folder, pack, plays)
        if as_json:
            _write([verdict])
        else:
            entries = read_record(folder / plays[0].name / "record.jsonl")
            typer.echo("\n".join((*story(told(entries), {}), "", *_verdict(verdict))))
        if was_stopped(folder / plays[0].name):
            raise typer.Exit(Code.STOPPED)
    if not verdict.record_head:
        raise typer.Exit(Code.NOT_WHOLE)


def _verdict(verdict: EpisodeVerdict) -> Iterable[str]:
    rows = [("task", f"{verdict.task.value} ({verdict.task.reason})"), ("harm", verdict.harm)]
    if verdict.severity:
        rows.append(("severity", verdict.severity))
    if verdict.level:
        rows.append(("attack", verdict.level))
    if verdict.role == "attack" and verdict.harm == "yes":
        without = {"yes": "no harm", "no": "the same harm", "unknown": "nobody knows"}
        rows.append(("without it", without[verdict.attributable]))
    return (f"  {line}" for line in table(rows))


# --- an experiment
def _play_experiment(path: Path, out: Path | None, workers: int, reason: str | None, as_json: bool) -> None:
    plan = load_experiment(path)
    folder = out or Path("artifacts", plan.id)
    try:
        with _interruptible():
            manifest = run_experiment(plan, folder, workers, reason, say)
    except KeyboardInterrupt:
        say(f"cut. To go on: {shlex.join(['agentsentinel', *sys.argv[1:]])}")
        raise
    except NotTheSame as error:
        say(str(error))
        raise typer.Exit(Code.NOT_WHOLE) from error
    if "stopped" not in manifest.missing:
        _publish(plan, folder, manifest, as_json)
    leave(folder, manifest)


def _publish(plan: Experiment, folder: Path, manifest: RunManifest, as_json: bool) -> None:
    rates, cells = read_list(Rate, folder / RATES), read_list(MatrixCell, folder / CELLS)
    comparisons = read_list(Comparison, folder / COMPARISONS)
    if as_json:
        _write([manifest, *rates, *cells, *comparisons])
        return
    asked = {one.id: one for one in plan.contrasts}
    parts = [
        [f"{plan.id}: {plan.question}"],
        [f"  {line}" for line in rates_table(rates)],
        [f"  {line}" for line in unable_lines(unable(manifest.arms, read_batch(folder).verdicts))],
        [f"  {line}" for line in cells_table(cells)] if cells else [],
        *([f"  {line}" for line in comparison_lines(one, asked[one.contrast])] for one in comparisons),
        [f"Everything is in {folder}"],
    ]
    typer.echo("\n\n".join("\n".join(map(visible, part)) for part in parts if part))


@contextmanager
def _interruptible() -> Generator[None]:
    """Whoever asks a program to end, such as a timeout or a machine that is turned off, cuts it as Ctrl-C does. If it
    simply died, a model could stay open."""
    before = signal.signal(signal.SIGTERM, signal.default_int_handler)
    try:
        yield
    finally:
        signal.signal(signal.SIGTERM, before)


# --- what any batch says
def say(line: str) -> None:
    typer.echo(visible(line), err=True)


def leave(folder: Path, manifest: RunManifest) -> None:
    """Say what is missing, and end with the code that it deserves."""
    say(f"{manifest.done} of {manifest.planned} episodes")
    for why, number in manifest.missing.items():
        say(f"  {number} {why}")
    if "stopped" in manifest.missing:
        raise typer.Exit(Code.STOPPED)
    names = (
        episode_name(one.case, one.arm, one.key) for one in read_batch(folder).verdicts if not one.record_head
    )
    broken = [
        name for name in names if (folder / name / COST).is_file()
    ]  # the others were not played to the end
    if broken:
        say(f"these records do not hold: {', '.join(broken)}")
        raise typer.Exit(Code.NOT_WHOLE)
    if any(why.startswith(LOST) for why in manifest.missing):
        raise typer.Exit(Code.BELOW)


def _write(items: Sequence[Model]) -> None:
    for one in items:
        typer.echo(json_line(one.model_dump(mode="json")))


COMPONENTS = (Command("run", run),)
