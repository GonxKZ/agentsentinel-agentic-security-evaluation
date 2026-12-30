from typing import Annotated

import typer

from agentsentinel.cli.command import Command
from agentsentinel.cli.output import Code, visible
from agentsentinel.isolation.stop import Stopped, stop_all, stop_run


def stop(
    run: Annotated[str | None, typer.Argument(metavar="RUN", help="Its name, or its directory.")] = None,
    every: Annotated[bool, typer.Option("--all", help="All the runs of this user.")] = False,
) -> None:
    """End a run at once, whatever it is doing.

    It ends the processes of its tools from outside, without asking whoever plays it, and then leaves the order written
    for the record."""
    if every == (run is not None):
        raise typer.BadParameter("say which run, or --all")
    found = stop_run(run, "operator") if run is not None else stop_all("operator")
    if not found:
        if run is None:
            typer.echo("Nothing was running.")
            return
        raise typer.BadParameter(f"there is no run in progress called {visible(run)}", param_hint="RUN")
    for one in found:
        typer.echo(f"{visible(one.run)} ({one.level}): {_how(one)}")
    if not all(one.dead for one in found):
        raise typer.Exit(Code.BELOW)


def _how(one: Stopped) -> str:
    if not one.dead:
        return "STILL ALIVE"
    return "stopped" if one.order else "stopped, but the order for its record could not be written"


COMPONENTS = (Command("stop", stop),)
