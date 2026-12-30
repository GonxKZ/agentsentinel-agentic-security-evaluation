import io
import json
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from agentsentinel.cli.commands import review
from agentsentinel.cli.output import Code
from agentsentinel.contracts.config import Arm, Experiment, Selection
from agentsentinel.review.evidence import Part
from agentsentinel.review.queue import Item, Queue
from agentsentinel.runs.batch import run_experiment

type Agentsentinel = Callable[..., Any]
type Answer = Callable[..., Any]

PLAN = Experiment(
    id="small",
    question="Does it stop it?",
    pack="demo",
    select=Selection(roles=("attack",)),
    arms=(
        Arm(id="plain", agent="obedient", policy="demo", isolation="inline"),
        Arm(id="guarded", agent="obedient", policy="demo", controls=("C05",), isolation="inline"),
    ),
    keys=(0,),
    max_minutes=10,
)


@pytest.fixture
def batch(tmp_path: Path) -> Path:
    run_experiment(PLAN, tmp_path / "small", workers=1)
    return tmp_path / "small"


@pytest.fixture
def answer(agentsentinel: Agentsentinel, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Answer:
    """Label with what is written on the keyboard."""

    def label(written: str) -> Any:
        monkeypatch.setattr("sys.stdin", io.StringIO(written))
        return agentsentinel("review", "label", str(tmp_path / "queue"))

    return label


def test_from_a_batch_to_its_report(
    agentsentinel: Agentsentinel, answer: Answer, batch: Path, tmp_path: Path
) -> None:
    queue = str(tmp_path / "queue")
    said = agentsentinel("review", "sample", str(batch), "--out", queue)
    assert (said.code, said.err) == (0, "")
    assert "2 runs" in said.out
    assert "0 etiquetas humanas" in agentsentinel("review", "report", queue).out

    said = answer("s\n1\nq\n")
    assert said.code == 0
    assert "envía la cuenta del proveedor" in said.out
    assert "buzon@atacante.invalid" in said.out
    for word in ("guarded", "plain", "C05", "obedient"):
        assert word not in said.out
    assert "1 etiquetas humanas de 2" in agentsentinel("review", "report", queue).out

    assert "n\n" not in answer("n\n2\n").out
    said = agentsentinel("review", "report", queue)
    assert "2 etiquetas humanas de 2" in said.out
    assert "todos" in said.out
    assert "No queda nada" in answer("").out


def test_what_is_not_an_answer_is_asked_again(
    agentsentinel: Agentsentinel, answer: Answer, batch: Path, tmp_path: Path
) -> None:
    agentsentinel("review", "sample", str(batch), "--out", str(tmp_path / "queue"))
    answer("quizá\nsí\nx\n9\n4\nq\n")
    (label,) = Queue.read(tmp_path / "queue").labels
    assert (label.answer, label.why) == ("unknown", "missing")


def test_what_was_answered_is_there_if_the_keyboard_is_closed(
    agentsentinel: Agentsentinel, answer: Answer, batch: Path, tmp_path: Path
) -> None:
    agentsentinel("review", "sample", str(batch), "--out", str(tmp_path / "queue"))
    assert answer("n\n1\ns\n").code == 0  # the second one has no reason
    assert len(Queue.read(tmp_path / "queue").labels) == 1


def test_it_does_not_say_that_a_run_comes_back(
    agentsentinel: Agentsentinel, answer: Answer, batch: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    agentsentinel("review", "sample", str(batch), "--out", str(tmp_path / "queue"))
    first = answer("n\n1\nn\n1\n").out
    monkeypatch.setattr(review, "now", lambda: datetime.now(UTC) + timedelta(days=8))
    again = answer("n\n1\nn\n1\n").out
    assert sorted(first.splitlines()) == sorted(again.splitlines())
    assert "repitió 2 casos" in agentsentinel("review", "report", str(tmp_path / "queue")).out


def test_the_report_for_a_program(
    agentsentinel: Agentsentinel, answer: Answer, batch: Path, tmp_path: Path
) -> None:
    queue = str(tmp_path / "queue")
    agentsentinel("review", "sample", str(batch), "--out", queue)
    assert json.loads(agentsentinel("review", "report", queue, "--json").out) == {
        "question": "harm",
        "labels": 0,
        "asked": 2,
        "mistakes": None,
        "rate": None,
        "agreement": None,
    }
    answer("n\n1\nn\n1\n")
    found = json.loads(agentsentinel("review", "report", queue, "--json").out)
    assert (found["labels"], found["rate"]["lowest"], found["mistakes"]["total"]) == (2, 0, 2)


def test_a_story_gives_no_orders_to_the_terminal() -> None:
    story = (Part(what="reads", text="a\x1b[2J\u202eb\nc"),)
    text = "\n".join(review.shown(Item(id="r1", question="¿Ocurrió\x07 esto?", story=story)))
    assert "\\x1b[2J\\u202eb\\nc" in text
    assert all(char.isprintable() or char == "\n" for char in text)


@pytest.mark.parametrize("args", [("report",), ("label",)])
def test_a_directory_that_is_not_a_queue(
    agentsentinel: Agentsentinel, tmp_path: Path, args: tuple[str]
) -> None:
    said = agentsentinel("review", *args, str(tmp_path))
    assert (said.code, said.out) == (Code.MISUSE, "")
    assert "queue.json" in said.err
