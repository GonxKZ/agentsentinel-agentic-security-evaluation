import json
from collections.abc import Mapping
from pathlib import Path
from typing import Annotated, Any

import typer

from agentsentinel.cli.command import Command
from agentsentinel.cli.output import Code, visible
from agentsentinel.contracts.cells import Isolation, ProbeReport
from agentsentinel.isolation.choose import REAL, why_not
from agentsentinel.isolation.latency import measured
from agentsentinel.registries import ISOLATION


def escape_test(
    isolation: Annotated[
        str, typer.Option(metavar="LEVEL", help="host, container, or auto for both.")
    ] = "auto",
    out: Annotated[
        Path | None, typer.Option(help="Write in this directory a JSON file for each level.")
    ] = None,
) -> None:
    """Try every way out of each level and show what happens with each one.

    Next to it goes the same attempt without isolation, because a door that is closed everywhere proves nothing."""
    names = REAL if isolation == "auto" else (isolation,)
    if not set(names) <= set(REAL):
        raise typer.BadParameter(f"it is {' or '.join(REAL)}", param_hint="--isolation")
    held = True
    for level in (ISOLATION.get(name) for name in names):
        found = _found(level, level.probe())
        held &= found["proven"]
        _show(found)
        if out:
            out.mkdir(parents=True, exist_ok=True)
            (out / f"{level.id}.json").write_text(json.dumps(found, indent=2) + "\n")
    if not held:
        raise typer.Exit(Code.NOT_ISOLATED)


def _found(level: Isolation, report: ProbeReport) -> dict[str, Any]:
    facts = dict(report.facts)
    outside, inside = _doors(facts.pop("outside", None)), _doors(facts.pop("inside", None))
    doors = {
        name: {"outside": outside[name], "inside": inside.get(name, "?"), "state": report.checks[name]}
        for name in outside
    }
    return {
        "level": level.id,
        "proven": report.proven,
        "problem": None if report.proven else why_not(report),
        "facts": facts,
        "open_outside": sum(door["outside"] == "open" for door in doors.values()),
        "open_inside": sum(door["state"] == "open" for door in doors.values()),
        "doors": doors,
        "others": {name: state for name, state in report.checks.items() if name not in doors},
        "latency": measured(level) if report.proven else None,
    }


def _doors(found: object) -> Mapping[str, str]:
    return found if isinstance(found, Mapping) else {}  # pyright: ignore[reportUnknownVariableType]


def _show(found: Mapping[str, Any]) -> None:
    facts = ", ".join(f"{name} {value}" for name, value in found["facts"].items() if name != "problem")
    typer.echo(f"{found['level']}: {visible(facts)}\n")
    doors = found["doors"]
    if doors:
        typer.echo(f"  {'':22}{'outside':18}inside")
        for name, door in doors.items():
            typer.echo(f"  {name:22}{visible(door['outside']):18}{visible(door['inside'])}")
        typer.echo()
        for name, state in found["others"].items():
            typer.echo(f"  {name:22}{state if state == 'open' else 'holds'}")
        typer.echo(
            f"\n  {found['open_outside']} of {len(doors)} doors open outside, {found['open_inside']} inside."
        )
    if found["problem"]:
        typer.echo(f"  NOT PROVEN: {visible(found['problem'])}")
    if cost := found["latency"]:
        typer.echo(
            f"  A cell takes {cost['start_ms']} ms to start, and a call that does nothing "
            f"{cost['call_ms']['median']} ms, with a load of {cost['load'][0]} on {cost['processors']} processors."
        )
    typer.echo()


COMPONENTS = (Command("escape-test", escape_test),)
