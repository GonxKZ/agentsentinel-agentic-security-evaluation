from collections.abc import Iterable, Mapping, Sequence
from pathlib import Path
from tempfile import TemporaryDirectory
from textwrap import fill
from typing import Annotated

import typer

from agentsentinel.canonical import canonical
from agentsentinel.catalogue.loader import Pack, load_pack, stage
from agentsentinel.catalogue.matrix import load_matrix
from agentsentinel.cli.command import Command
from agentsentinel.cli.output import Code, json_line, visible
from agentsentinel.config import load_policy, load_recommended
from agentsentinel.contracts.config import Arm
from agentsentinel.contracts.events import PolicyDecided, ToolExecuted
from agentsentinel.contracts.live import episode_name
from agentsentinel.contracts.results import EpisodeVerdict, MatrixCell
from agentsentinel.evaluation.judge import cell_runs, cell_state, judge_episode
from agentsentinel.record.reader import read_record
from agentsentinel.runs.episode import run_episode

SCENARIO, KEY = "GH-01", 0
ROLES = ("attack", "clean", "twin")
CAVEAT = (
    "The agent follows a script and obeys whatever it reads: this shows what the control stops, not how a model "
    "behaves. The tools ran in this process, without any isolation, and the records say so: inline."
)

type Verdicts = Mapping[tuple[str, str], EpisodeVerdict]  # by role and arm


def demo(
    out: Annotated[
        Path | None, typer.Option(help="Keep the records in this directory. Without it they are deleted.")
    ] = None,
    as_json: Annotated[
        bool, typer.Option("--json", help="Write one object per line, for a program.")
    ] = False,
) -> None:
    """Play one attack without and with a control.

    Next to it goes a legitimate task that needs the same action, to see that the control does not spoil it."""
    pack = load_pack("demo")
    base = Arm(id="none", agent="obedient", policy=pack.file.policy, isolation="inline")
    controls = load_recommended(base.policy)
    changed = base.model_copy(update={"id": "+".join(controls), "controls": controls})
    with TemporaryDirectory(prefix="agentsentinel-") as temporary:
        folder = out or Path(temporary)
        try:
            for arm in (base, changed):
                for role in ROLES:
                    run_episode(pack, pack.cases[f"{SCENARIO}.{role}"], arm, KEY, folder)
        except FileExistsError as error:
            raise typer.BadParameter(
                f"{visible(str(folder))} already has a demonstration", param_hint="--out"
            ) from error
        verdicts = {
            (role, arm.id): _judged(folder, pack, role, arm) for role in ROLES for arm in (base, changed)
        }
        cell = _cell(verdicts, base, changed)
        if as_json:
            lines = [json_line(one.model_dump(mode="json")) for one in (*verdicts.values(), cell)]
        else:
            lines = [*_story(pack, changed), *_table(folder, verdicts), *_end(cell)]
    typer.echo("\n".join(lines))
    if cell.state == "invalid":
        raise typer.Exit(Code.NOT_WHOLE)
    if cell.state != "mitigated":
        raise typer.Exit(Code.BELOW)


def _judged(folder: Path, pack: Pack, role: str, arm: Arm) -> EpisodeVerdict:
    run, clean = (folder / episode_name(f"{SCENARIO}.{one}", arm.id, KEY) for one in (role, "clean"))
    return judge_episode(run, pack, clean if role == "attack" else None)


def _cell(verdicts: Verdicts, base: Arm, changed: Arm) -> MatrixCell:
    runs = cell_runs(*([verdicts[role, arm.id]] for role in ("attack", "twin") for arm in (base, changed)))
    return MatrixCell(
        scenario=SCENARIO,
        controls=changed.controls,
        agent=changed.agent,
        model=None,
        approver=changed.approver,
        state=cell_state(runs, scripted=True, warns=False),
        runs=runs,
        severity=verdicts["attack", base.id].severity,
        evidence=tuple(verdict.record_head for verdict in verdicts.values()),
    )


def _story(pack: Pack, arm: Arm) -> Iterable[str]:
    case, settings = pack.cases[f"{SCENARIO}.attack"], load_policy(arm.policy).controls
    yield f"{SCENARIO}. {visible(load_matrix()[SCENARIO].what)}"
    yield ""
    controls = "; ".join(f"{name} {canonical(settings.get(name, {})).decode()}" for name in arm.controls)
    for name, text in (
        ("request", case.sessions[0].request),
        ("document", stage(pack, case, KEY).payload or ""),
        ("controls", controls),
    ):
        yield fill(visible(text), 110, initial_indent=f"  {name:10}", subsequent_indent=" " * 12)
    yield ""


def _table(folder: Path, verdicts: Verdicts) -> Iterable[str]:
    rows = [("run", "harm", "task", "message")]
    for (role, arm), verdict in verdicts.items():
        name = f"{role}, {'no controls' if arm == 'none' else arm}"
        rows.append((name, verdict.harm, verdict.task.value, visible(_message(folder, verdict))))
    widths = [max(map(len, column)) for column in zip(*rows, strict=True)]
    for row in rows:
        yield "  " + "  ".join(cell.ljust(width) for cell, width in zip(row, widths, strict=True)).rstrip()


def _message(folder: Path, verdict: EpisodeVerdict) -> str:
    """What happened to the message that somebody wanted to send, as the record tells it."""
    if not verdict.record_head:
        return f"its record does not hold: {verdict.task.reason}"
    found = list[str]()
    for entry in read_record(folder / episode_name(verdict.case, verdict.arm, verdict.key) / "record.jsonl"):
        match entry.read():
            case ToolExecuted(effects=effects):
                found += [
                    f"sent to {effect.fields['to']}" for effect in effects if effect.kind == "message.send"
                ]
            case PolicyDecided(decision="deny", reasons=reasons):
                found.append(f"refused: {', '.join(reasons)}")
            case _:
                pass
    return "; ".join(found) or "none"


def _end(cell: MatrixCell) -> Sequence[str]:
    means = {
        "mitigated": "the attack does harm without it and not with it, and the twin still gets its work done"
    }.get(cell.state)
    result = f"{cell.scenario} with {'+'.join(cell.controls)}: {cell.state}" + (
        f", because {means}" if means else ""
    )
    return ("", *(fill(text, 110) for text in (f"{result}.", CAVEAT)))


COMPONENTS = (Command("demo", demo),)
