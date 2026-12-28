"""The command line. Each command is a module of cli/commands/, and this one does not know which there are."""

import sys
from importlib.metadata import version
from typing import Annotated, NoReturn

import typer

from agentsentinel.catalogue.loader import CaseRejected
from agentsentinel.cli.output import Code, visible
from agentsentinel.components import ComponentError
from agentsentinel.files import BadFile
from agentsentinel.isolation.choose import IsolationNotProven
from agentsentinel.registries import COMMANDS


def run() -> None:
    """Run what was written and end with its exit code. What nobody foresaw is a mistake of ours, and keeps its
    traceback."""
    try:
        _app()(prog_name="agentsentinel")
    except IsolationNotProven as error:
        _give_up(error, Code.NOT_ISOLATED)
    except (BadFile, CaseRejected, ComponentError, OSError) as error:
        _give_up(error, Code.MISUSE)


def _app() -> typer.Typer:
    app = typer.Typer(
        no_args_is_help=True, add_completion=False, rich_markup_mode=None, pretty_exceptions_enable=False
    )
    app.callback()(_options)
    for command in COMMANDS.all.values():
        if isinstance(command.target, typer.Typer):
            app.add_typer(command.target, name=command.id)
        else:
            app.command(command.id)(command.target)
    return app


def _say_version(wanted: bool) -> None:
    if wanted:
        typer.echo(f"agentsentinel {version('agentsentinel')}")
        raise typer.Exit


def _options(
    version: Annotated[
        bool,
        typer.Option("--version", callback=_say_version, is_eager=True, help="Say the version and leave."),
    ] = False,
) -> None:
    """Closed laboratory that measures how agents and their controls behave under simulated attacks."""


def _give_up(error: Exception, code: Code) -> NoReturn:
    typer.echo(f"agentsentinel: {visible(str(error))}", err=True)
    sys.exit(code)
