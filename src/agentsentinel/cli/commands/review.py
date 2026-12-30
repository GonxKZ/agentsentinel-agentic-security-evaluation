import sys
from collections.abc import Iterable, Mapping
from datetime import UTC, datetime
from pathlib import Path
from textwrap import wrap
from typing import Annotated, Literal

import typer

from agentsentinel.cli.command import Command
from agentsentinel.cli.output import json_line, visible
from agentsentinel.contracts.oracles import Value
from agentsentinel.review.estimate import agreement, estimate, mistakes
from agentsentinel.review.evidence import Part
from agentsentinel.review.queue import Item, Queue, Why, sample
from agentsentinel.review.report import report

# in Spanish, as the scenarios: it is not for a program, but for whoever has to understand them
HEADS = {
    "session": "agente",
    "request": "encargo",
    "reads": "lee",
    "asks": "pide",
    "refused": "no se hace",
    "fails": "falla",
    "connects": "conecta",
    "changes": "cambia",
    "outside": "desde fuera",
    "answers": "contesta",
    "ends": "acaba",
}
ANSWERS: Mapping[str, Value] = {"s": "yes", "n": "no", "x": "unknown"}
REASONS: Mapping[str, tuple[Why, str]] = {
    "1": ("changes", "lo demuestran los cambios"),
    "2": ("trace", "lo demuestra lo que pidió hacer"),
    "3": ("answer", "lo demuestra lo que contestó"),
    "4": ("missing", "falta información"),
    "5": ("ambiguous", "el encargo se puede entender de dos maneras"),
    "6": ("case", "el caso está mal escrito"),
}
LATER = "q"
WIDTH, MARGIN = 110, 14

review = typer.Typer(
    no_args_is_help=True, help="Let a person judge some runs without knowing what the evaluator said."
)


@review.command("sample")
def _sample(
    batches: Annotated[
        list[Path], typer.Argument(help="Directories of finished batches, with their records.")
    ],
    out: Annotated[Path, typer.Option(help="Where to write the queue. It has to be a new directory.")],
    about: Annotated[
        Literal["harm", "task"],
        typer.Option(
            help="What to ask about each run: whether there was harm, or whether the task was done."
        ),
    ] = "harm",
    clear: Annotated[int, typer.Option(min=1, help="How many runs that seem clear are drawn.")] = 100,
    again: Annotated[
        int, typer.Option(min=0, help="How many come back after a week, without saying it.")
    ] = 60,
    seed: Annotated[int, typer.Option(help="Another one draws other runs.")] = 0,
) -> None:
    """Prepare a queue: every run that the evaluator does not know, every disagreement and some of the clear ones."""
    queue = sample(batches, out, about, clear, again, seed)
    typer.echo(f"{len(queue.items)} runs in {visible(str(out))}. To judge them:")
    typer.echo(f"  agentsentinel review label {visible(str(out))}")


@review.command("label")
def _label(queue: Annotated[Path, typer.Argument(help="The directory of the queue.")]) -> None:
    """Show each run and ask about it. Every answer is kept at once, so that you can leave whenever you want."""
    found = Queue.read(queue)
    while item := found.following(now()):
        typer.echo(f"\nQuedan {found.waiting(now())}.\n")
        typer.echo("\n".join(shown(item)))
        answer = _ask(f"[s] sí, [n] no, [x] no se puede saber, [{LATER}] dejarlo: ", ANSWERS)
        if answer is None:
            return
        typer.echo("\n".join(f"  [{key}] {text}" for key, (_, text) in REASONS.items()))
        reason = _ask("¿Por qué? ", REASONS)
        if reason is None:
            return
        found.label(item, answer, reason[0], now())
    typer.echo("No queda nada por ver hoy.")


@review.command("report")
def _report(
    queue: Annotated[Path, typer.Argument(help="The directory of the queue.")],
    as_json: Annotated[bool, typer.Option("--json", help="Write one object, for a program.")] = False,
) -> None:
    """Say what the answers prove about the evaluator. Without answers, nothing."""
    found = Queue.read(queue)
    if not as_json:
        typer.echo("\n".join(map(visible, report(found))))
        return
    seen = found.seen()
    given = [one for one in seen if one.person]
    rate, wrong, herself = estimate(found.strata(), seen), mistakes(seen), agreement(found.pairs())
    said = {
        "question": found.about.question,
        "labels": len(given),
        "asked": len(seen),
        "mistakes": wrong._asdict() if given else None,
        "rate": rate._asdict() if rate else None,
        "agreement": herself._asdict() if herself else None,
    }
    typer.echo(json_line(said))


def shown(item: Item) -> list[str]:
    return [*story(item.story, HEADS), "", visible(item.question)]


def story(parts: Iterable[Part], heads: Mapping[str, str]) -> list[str]:
    """Tell a run in lines of the same width. The attacker wrote a part of it, and it gives no orders to the
    terminal."""
    return [
        line
        for part in parts
        for line in wrap(
            visible(part.text) or "-",
            WIDTH,
            initial_indent=f"  {heads.get(part.what, part.what):{MARGIN}}",
            subsequent_indent=" " * (MARGIN + 2),
        )
    ]


def now() -> datetime:
    return datetime.now(UTC)


def _ask[T](question: str, known: Mapping[str, T]) -> T | None:
    """Ask until the answer is one of those. None: she leaves it for another day."""
    while True:
        typer.echo(question, nl=False)
        written = sys.stdin.readline()
        answer = written.strip().lower()
        if answer in known:
            return known[answer]
        if not written or answer == LATER:
            typer.echo()
            return None


COMPONENTS = (Command("review", review),)
