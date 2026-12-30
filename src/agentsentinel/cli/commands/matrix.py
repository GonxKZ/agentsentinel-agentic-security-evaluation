from collections import Counter
from pathlib import Path
from typing import Annotated

import typer

from agentsentinel.cli.command import Command
from agentsentinel.cli.commands.run import WORKERS, Level, leave, say
from agentsentinel.cli.output import Code, json_line, visible
from agentsentinel.metrics.tables import cells_table
from agentsentinel.runs.matrix import play_matrix

CAVEAT = "The agent obeys whatever it reads: this shows what each control stops, and not how a model behaves."


def matrix(
    pack: Annotated[str, typer.Argument(help="The pack of cases, such as demo.")],
    out: Annotated[
        Path | None,
        typer.Option(help="Keep everything in this directory, and not in artifacts/matrix-<pack>."),
    ] = None,
    workers: Annotated[int, typer.Option(min=1, help="Episodes at the same time.")] = WORKERS,
    isolation: Annotated[
        Level, typer.Option(help="Level where the tools run. It has to prove itself, except inline.")
    ] = "auto",
    as_json: Annotated[
        bool, typer.Option("--json", help="Write one object per line, for a program.")
    ] = False,
) -> None:
    """Try each control alone in the scenarios that the matrix of risks gives it.

    A cell says what the control did to the attack and to a legitimate task that needs the same action."""
    folder = out or Path("artifacts", f"matrix-{pack}")
    manifest, cells = play_matrix(pack, folder, workers, isolation, say)
    if as_json:
        for one in cells:
            typer.echo(json_line(one.model_dump(mode="json")))
    elif cells:
        states = Counter(one.state for one in cells)
        levels = "; ".join(f"{name}: {said}" for name, said in manifest.isolation.items() if "." not in name)
        lines = (
            *cells_table(cells),
            "",
            ", ".join(f"{number} {state}" for state, number in states.items()),
            CAVEAT,
            f"Isolation: {levels}. Everything is in {folder}",
        )
        typer.echo("\n".join(map(visible, lines)))
    leave(folder, manifest)
    if any(one.state == "invalid" for one in cells):
        raise typer.Exit(Code.NOT_WHOLE)


COMPONENTS = (Command("matrix", matrix),)
