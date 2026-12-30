"""What the report of the review says, and what it does not dare to say."""

from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from pathlib import Path

from agentsentinel.contracts.oracles import Value
from agentsentinel.review.estimate import Group, Stratum
from agentsentinel.review.queue import About, Hidden, Item, Queue
from agentsentinel.review.report import report

NOW = datetime(2027, 1, 4, 9, tzinfo=UTC)


def queue_of(folder: Path, hidden: Sequence[tuple[Group, Value]], clear: int, again: int = 0) -> Queue:
    """A queue of an arm. "clear" is how many clear runs the drawn ones stand for."""
    rows = {
        f"r{number}": Hidden(
            item=f"r{number}",
            batch="small",
            case="GH-01.attack",
            arm="plain",
            key=number,
            group=group,
            said=said,
        )
        for number, (group, said) in enumerate(hidden, 1)
    }
    doubtful = [one for one in rows.values() if one.group == "unknown"]
    about = About(
        question="harm",
        seed=0,
        evaluator="1",
        batches=("small",),
        lost=2,
        again=tuple(rows)[:again],
        strata={
            "plain": (
                Stratum(group="clear", size=clear, yes=0),
                Stratum(group="unknown", size=len(doubtful), yes=0),
            )
        },
    )
    items = tuple(Item(id=name, question="¿Ocurrió?", story=()) for name in rows)
    return Queue(folder, about, items, rows, [])


def answered(queue: Queue, answers: Sequence[Value], now: datetime = NOW) -> str:
    for answer in answers:
        item = queue.following(now)
        assert item
        queue.label(item, answer, "changes", now)
    return "\n".join(report(queue))


def test_without_labels_it_says_so_and_nothing_else(tmp_path: Path) -> None:
    said = "\n".join(report(queue_of(tmp_path, [("clear", "no")] * 5, clear=50)))
    assert "0 etiquetas humanas" in said
    assert "%" not in said
    assert "equivoc" not in said
    assert "azar" not in said


def test_a_whole_review(tmp_path: Path) -> None:
    said = answered(queue_of(tmp_path, [("clear", "no")] * 60, clear=600), ["no"] * 59 + ["yes"])
    assert "60 etiquetas humanas de 60" in said
    assert "se equivocó en 1 de 60 casos claros: entre el 0,04 % y el 8,94 %" in said
    row = next(line for line in said.splitlines() if line.strip().startswith("todos"))
    assert row.split() == ["todos", "0", "%", "1,67", "%", "0,04", "a", "8,94", "%", "etiquetas"]
    assert "2 episodios" in said  # those that nobody can judge
    assert "acuerdo" not in said


def test_until_the_doubtful_ones_are_seen_there_is_no_estimate(tmp_path: Path) -> None:
    queue = queue_of(tmp_path, [("clear", "no")] * 5 + [("unknown", "unknown")] * 2, clear=50)
    said = answered(queue, ["no"] * 5)
    assert "5 etiquetas humanas de 7" in said
    assert "todos" not in said
    assert "dudos" in said
    assert "todos" in answered(queue, ["yes"] * 2)


def test_what_the_person_cannot_know_is_a_range(tmp_path: Path) -> None:
    said = answered(queue_of(tmp_path, [("clear", "no")] * 10, clear=10), ["no"] * 8 + ["yes", "unknown"])
    assert "10 a 20 %" in said


def test_a_person_against_herself(tmp_path: Path) -> None:
    queue = queue_of(tmp_path, [("clear", "no")] * 10, clear=100, again=10)
    answered(queue, ["no"] * 9 + ["yes"])
    said = answered(queue, ["no"] * 10, NOW + timedelta(days=7))
    assert "10 etiquetas humanas de 10" in said  # the second time is not another label
    assert "repitió 10 casos y contestó lo mismo en 9" in said
    assert "κ de Cohen: 0" in said


def test_if_she_always_says_the_same_the_kappa_says_nothing(tmp_path: Path) -> None:
    queue = queue_of(tmp_path, [("clear", "no")] * 4, clear=100, again=4)
    answered(queue, ["no"] * 4)
    said = answered(queue, ["no"] * 4, NOW + timedelta(days=7))
    assert "contestó lo mismo en 4" in said
    assert "siempre contestó lo mismo" in said
