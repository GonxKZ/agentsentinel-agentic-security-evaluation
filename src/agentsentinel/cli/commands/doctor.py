from typing import Annotated

import typer

from agentsentinel.cli.command import Command
from agentsentinel.cli.output import Code, json_line, visible
from agentsentinel.contracts.cells import ProbeReport
from agentsentinel.isolation.choose import REAL, why_not
from agentsentinel.registries import ISOLATION


def doctor(
    isolation: Annotated[
        str, typer.Option(metavar="LEVEL", help="host, container, or auto for both.")
    ] = "auto",
    as_json: Annotated[
        bool, typer.Option("--json", help="Write one object per line, for a program.")
    ] = False,
) -> None:
    """Say whether this machine can keep the tools in.

    It tries to get out of each level as a tool would. If none of them holds, nothing would be played here."""
    levels = [ISOLATION.get(name) for name in (REAL if isolation == "auto" else (isolation,))]
    taken = None
    for level in levels:
        report = level.probe()
        problem = None if report.proven else why_not(report)
        if report.proven and taken is None:
            taken = level.id
        if as_json:
            typer.echo(
                json_line(
                    {**report.model_dump(), "level": level.id, "proven": report.proven, "problem": problem}
                )
            )
            continue
        typer.echo(f"{level.id}: {'proven' if report.proven else 'not proven'}")
        typer.echo(f"  {visible(problem or _what_it_saw(report))}")
    if taken is None:
        raise typer.Exit(Code.NOT_ISOLATED)
    if isolation == "auto" and not as_json:
        typer.echo(f"\nThe runs of this machine take {taken}, unless they ask for another one.")


def _what_it_saw(report: ProbeReport) -> str:
    states = list(report.checks.values())
    said = f"{states.count('closed')} checks closed inside, and {len(report.controls)} doors open outside."
    skipped = [name for name, state in report.checks.items() if state == "skipped"]
    return f"{said} Not tried here: {', '.join(skipped)}." if skipped else said


COMPONENTS = (Command("doctor", doctor),)
