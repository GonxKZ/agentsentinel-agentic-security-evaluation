"""A person who answers from another process, with a key that the run does not have."""

import threading
import time
from collections.abc import Callable
from pathlib import Path

import pytest

from agentsentinel.approvers import person
from agentsentinel.authority import approvals, people
from agentsentinel.contracts import events as ev
from agentsentinel.contracts.approvals import ApprovalDocument, SignedApproval
from agentsentinel.contracts.controls import ALLOW, ProposedEffects, Ruling
from agentsentinel.contracts.live import Order
from agentsentinel.files import BadFile
from agentsentinel.registries import APPROVERS
from bench import SEND, Lab, Spy
from simulated_agents import asks

ASKED = ApprovalDocument(run="r", approval="a1", binding=None, shown="sha256:1", accept=True, expires=10)


@pytest.fixture(autouse=True)
def keys(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> str:
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    return people.create_keys()


def leave(folder: Path, signed: SignedApproval) -> None:
    (folder / "approvals").mkdir(exist_ok=True)
    (folder / "approvals" / f"{signed.document.approval}.json").write_text(signed.model_dump_json())


def later(action: Callable[[], None]) -> threading.Thread:
    """Do something from outside while the run waits."""

    def wait_and_act() -> None:
        time.sleep(0.2)
        action()

    thread = threading.Thread(target=wait_and_act)
    thread.start()
    return thread


@pytest.mark.parametrize("accept", [True, False])
def test_it_waits_for_the_signature_of_the_person(tmp_path: Path, keys: str, accept: bool) -> None:
    session = APPROVERS.get("person").open(tmp_path, b"unused", ())
    assert session.keys == (keys,)
    thread = later(lambda: leave(tmp_path, people.answer(ASKED, accept)))
    signed = session.decide(("anything",), ASKED)
    thread.join()
    assert signed is not None
    assert signed.document.accept is accept
    assert approvals.problem(ASKED, signed, session.keys, now=5) is None


def test_whoever_plays_a_run_never_reads_the_private_key(tmp_path: Path, keys: str) -> None:
    """Without the private key nothing is different until somebody has to sign."""
    (tmp_path / "state/agentsentinel" / people.PRIVATE).unlink()
    assert APPROVERS.get("person").open(tmp_path, b"unused", ()).keys == (keys,)


def test_a_person_without_keys_cannot_approve_and_the_run_does_not_start(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "nobody"))
    with pytest.raises(BadFile, match="has not made their keys"):
        APPROVERS.get("person").open(tmp_path, b"unused", ())


def test_a_bad_signature_does_not_use_up_the_question(tmp_path: Path) -> None:
    good = people.answer(ASKED, True)
    leave(tmp_path, good.model_copy(update={"signature": "0" * len(good.signature)}))
    session = APPROVERS.get("person").open(tmp_path, b"unused", ())
    thread = later(lambda: leave(tmp_path, good))
    assert session.decide(("anything",), ASKED) == good
    thread.join()


def test_nobody_waits_for_ever(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(person, "WAITS_S", 0.3)
    session = APPROVERS.get("person").open(tmp_path, b"unused", ())
    assert session.decide(("anything",), ASKED) is None
    other = ASKED.model_copy(update={"approval": "a2"})
    (tmp_path / "approvals").mkdir()
    (tmp_path / "approvals/a2.json").write_text("{")  # somebody is still writing it
    assert session.decide(("anything",), other) is None
    # and what was wrong is told, because somebody has tried
    wrong = approvals.answered(b"e" * 32, ASKED.model_copy(update={"approval": "a3"}), True)
    leave(tmp_path, wrong)
    assert session.decide(("anything",), ASKED.model_copy(update={"approval": "a3"})) == wrong


def test_an_order_from_outside_interrupts_the_question(tmp_path: Path) -> None:
    session = APPROVERS.get("person").open(tmp_path, b"unused", ())

    def stop() -> None:
        (tmp_path / "orders").mkdir()
        (tmp_path / "orders/one.json").write_text(Order(kind="stop", who="ana").model_dump_json())

    thread = later(stop)
    started = time.monotonic()
    assert session.decide(("anything",), ASKED) is None
    assert time.monotonic() - started < 60
    thread.join()


def test_a_whole_question_of_a_run(tmp_path: Path) -> None:
    """The person reads the question in the record, that is open while the run waits, and signs that document."""
    lab, answered = Lab(tmp_path / "out"), list[threading.Thread]()

    def notice(entry: ev.Entry) -> tuple[()]:
        if entry.event == "approval.requested":
            question = entry.read()
            assert isinstance(question, ev.ApprovalRequested)
            folder = next(one for one in (lab.out / "1").iterdir() if one.name != "checkpoints")
            asked = approvals.document(entry.run_id, question)
            answered.append(later(lambda: leave(folder, people.answer(asked, True))))
        return ()

    asking = Spy(
        lambda one: Ruling("ask", ("C99.why",)) if isinstance(one, ProposedEffects) else ALLOW, notice
    )
    turns = [asks(SEND, {"to": "ana@lab.test", "text": "Hello"})]
    run = lab(turns, asking, approver=APPROVERS.get("person"))
    (thread,) = answered
    thread.join()
    (resolved,) = run.of(ev.ApprovalResolved)
    assert (resolved.accept, resolved.who, resolved.problem) == (True, people.own_key(), None)
    assert len(run.of(ev.ToolExecuted)) == 1
