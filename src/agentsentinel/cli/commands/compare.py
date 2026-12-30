import shlex
from collections.abc import Iterator, Mapping, Sequence
from pathlib import Path
from typing import Annotated

import typer

from agentsentinel.catalogue.loader import load_pack
from agentsentinel.cli.command import Command
from agentsentinel.cli.output import Code, json_line, visible
from agentsentinel.contracts.config import Contrast, Experiment
from agentsentinel.contracts.results import Comparison
from agentsentinel.metrics.files import PLAN, read_batch, read_json, write_json
from agentsentinel.metrics.tables import comparison_lines
from agentsentinel.regression.compare import compare as compared
from agentsentinel.regression.compare import confirmations, family, is_shown

WORSE = ("critical_regression", "regression", "utility_loss", "not_comparable")
TOGETHER = "Several things have changed at the same time: the difference is that of all of them together."


def compare(
    before: Annotated[Path, typer.Argument(help="Directory of a finished batch.")],
    after: Annotated[
        Path | None, typer.Argument(help="That of another one. If not, two arms of the first are compared.")
    ] = None,
    base: Annotated[str | None, typer.Option(help="Arm of the first directory.")] = None,
    change: Annotated[str | None, typer.Option(help="Arm that is compared with it.")] = None,
    as_json: Annotated[
        bool, typer.Option("--json", help="Write one object per line, for a program.")
    ] = False,
) -> None:
    """Say what has changed between two versions, and whether attacks or legitimate work go worse now.

    It ends with 1 if something is worse, or if it cannot be known."""
    after = after or before
    asked = _asked(before, after, base, change)
    found, again = compared(before, after, asked), confirmations(before, after, asked)
    for folder, plan in again.items():
        write_json(_file_of(folder), plan)
    if as_json:
        for one in found:
            typer.echo(json_line(one.model_dump(mode="json")))
    else:
        typer.echo("\n\n".join("\n".join(map(visible, part)) for part in _told(found, asked, again)))
    if any(
        one.verdict in WORSE or (one.question == "non_inferiority" and not is_shown(one)) for one in found
    ):
        raise typer.Exit(Code.BELOW)


def _asked(before: Path, after: Path, base: str | None, change: str | None) -> tuple[Contrast, ...]:
    """What the experiment declared, or the three questions of always about the arms that are named. If nobody names
    them, about those that can only be one thing."""
    if base and change:
        return family(base, change)
    if base or change:
        raise typer.BadParameter("they go together", param_hint="--base --change")
    if after == before and (before / PLAN).is_file():
        declared = read_json(Experiment, before / PLAN).contrasts
        if declared:
            return declared
    mine, its = ([arm.id for arm in read_batch(folder).manifest.arms] for folder in (before, after))
    if after == before and len(mine) == 2:
        return family(*mine)
    if after != before:
        both = [name for name in mine if name in its]
        if both:
            return tuple(
                one.model_copy(update={"id": f"{name}.{one.id}"})
                for name in both
                for one in family(name, name)
            )
        if len(mine) == len(its) == 1:
            return family(mine[0], its[0])
    raise typer.BadParameter(
        f"say which arms: {visible(', '.join(mine))} before, and {visible(', '.join(its))} after",
        param_hint="--base --change",
    )


def _told(
    found: Sequence[Comparison], asked: Sequence[Contrast], again: Mapping[Path, Experiment]
) -> Iterator[Sequence[str]]:
    for one, question in zip(found, asked, strict=True):
        yield comparison_lines(one, question)
    if any(len(one.changed) > 1 for one in found):
        yield [TOGETHER]
    for folder, plan in again.items():
        yield [
            f"With a model, that harm may be chance: it is certain if it happens again with the keys {plan.keys[0]} "
            f"to {plan.keys[-1]}. To play them, and then compare again:",
            f"  {_command(folder, plan)}",
        ]


def _command(folder: Path, plan: Experiment) -> str:
    words = ["agentsentinel", "run", str(_file_of(folder)), "--out", str(folder)]
    if set(plan.select.base_tasks) & set(load_pack(plan.pack).file.held_out):
        words += ["--open-holdout", "to confirm a critical regression"]
    return shlex.join(words)


def _file_of(folder: Path) -> Path:
    return folder.with_name(f"{folder.name}.json")


COMPONENTS = (Command("compare", compare),)
