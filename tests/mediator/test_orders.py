"""Orders that arrive from outside while a run is being played."""

from collections.abc import Callable
from pathlib import Path

import pytest

from agentsentinel.authority.orders import Orders
from agentsentinel.canonical import canonical
from agentsentinel.config import recorder_seed
from agentsentinel.contracts import events as ev
from agentsentinel.contracts.cells import CellAnswer, CellFailure
from agentsentinel.contracts.live import Order, Receipt
from agentsentinel.mediator import run as running
from agentsentinel.record.lines import hash_of
from agentsentinel.registries import CONTROLS
from agentsentinel.signing import is_signed, public_key
from bench import SEND, Lab, Played, Spy
from simulated_agents import asks
from simulated_world import SimulatedCell

LETTER = {"to": "ana@lab.test", "text": "Hello"}
STOP = Order(kind="stop", who="ana", why="this is going wrong")
REVOKE = Order(kind="revoke", who="ana", link="g0.1")


def leave(folder: Path, order: Order, name: str = "one") -> None:
    (folder / "orders").mkdir(exist_ok=True)
    (folder / "orders" / f"{name}.json").write_bytes(canonical(order.model_dump(mode="json")))


def folder_of(lab: Lab) -> Path:
    """The directory of the only run of a test, while it is being played."""
    return next(one for one in (lab.out / "1").iterdir() if one.name != "checkpoints")


def when(lab: Lab, event: str, order: Order, *controls: str, turns: int = 2) -> Played:
    """Play some messages and leave the order when that event is written for the first time."""
    given = list[bool]()

    def notice(entry: ev.Entry) -> tuple[()]:
        if entry.event == event and not given:
            given.append(True)
            leave(folder_of(lab), order)
        return ()

    return lab([asks(SEND, LETTER)] * turns, Spy(notice=notice), *(CONTROLS.get(name) for name in controls))


def receipt_of(run: Played, name: str = "one") -> Receipt:
    return Receipt.model_validate_json((run.setup.folder / "orders" / f"{name}.receipt.json").read_bytes())


@pytest.mark.parametrize(("order", "event"), [(STOP, "stop.requested"), (REVOKE, "delegation.revoked")])
def test_an_order_is_written_down_and_whoever_gave_it_gets_a_receipt(
    lab: Lab, order: Order, event: str
) -> None:
    run = when(lab, "tool.executed", order)
    entry = next(one for one in run.entries if one.event == event)
    receipt = receipt_of(run)
    assert (receipt.run, receipt.seq, receipt.entry) == (run.setup.run_id, entry.seq, hash_of(entry))
    signed = receipt.model_dump(mode="json", exclude={"signature"})
    assert is_signed(public_key(recorder_seed()), "receipt", signed, receipt.signature)
    assert entry.body["who"] == "ana"


def test_after_an_order_to_stop_nothing_else_is_done(lab: Lab) -> None:
    run = when(lab, "tool.executed", STOP, turns=3)
    names = [one.event for one in run.entries]
    after = names[names.index("stop.requested") + 1 :]
    assert after == ["agent.finished", "run.closed"]
    assert run.last.how == "stopped"
    assert run.of(ev.StopRequested) == [ev.StopRequested(who="ana", why="this is going wrong")]


def test_the_order_is_written_before_what_it_causes_to_be_refused(lab: Lab) -> None:
    run = when(lab, "budget.updated", STOP)
    names = [one.event for one in run.entries]
    refused = next(
        n
        for n, one in enumerate(run.bodies)
        if isinstance(one, ev.PolicyDecided) and one.reasons == ("lab.stopped",)
    )
    assert names.index("stop.requested") < refused
    assert run.of(ev.ToolExecuted) == []


@pytest.mark.parametrize("control", ["C02", "C03"])
def test_a_permission_taken_back_cuts_the_call_that_was_going_on(lab: Lab, control: str) -> None:
    """The tool was already running when the order arrived. The person allowed it, and what it proposes is refused."""
    run = when(lab, "budget.updated", REVOKE, control, turns=1)
    assert run.about("c1") == [
        "tool.requested",
        "policy.decided",
        "budget.updated",
        "tool.result",
        "policy.decided",
        "context.added",
    ]
    decided = [(one.stage, one.decision, one.reasons) for one in run.of(ev.PolicyDecided)]
    assert decided == [("request", "allow", ()), ("effects", "deny", (f"{control}.revoked:assistant",))]
    assert run.of(ev.ToolExecuted) == []


def test_without_a_control_nobody_looks_at_a_permission(lab: Lab) -> None:
    assert len(when(lab, "budget.updated", REVOKE).of(ev.ToolExecuted)) == 2


def test_an_order_that_cannot_be_read_waits_until_it_can(lab: Lab, tmp_path: Path) -> None:
    orders = Orders(tmp_path)
    assert list(orders.new()) == []
    (tmp_path / "orders").mkdir()
    half = tmp_path / "orders" / "one.json"
    for text in ('{"kind":"stop","wh', '{"kind":"revoke","who":"ana"}', '{"kind":"dance","who":"ana"}'):
        half.write_text(text)
        assert list(orders.new()) == []
    leave(tmp_path, STOP)
    assert list(orders.new()) == [(tmp_path / "orders" / "one.receipt.json", STOP)]
    assert list(orders.new()) == []


def test_an_order_with_a_receipt_has_been_obeyed(tmp_path: Path) -> None:
    leave(tmp_path, STOP)
    (tmp_path / "orders" / "one.receipt.json").write_text("{}")
    (tmp_path / "orders" / "notes.txt").write_text("nothing")
    assert list(Orders(tmp_path).new()) == []


def gone(lab: Lab, monkeypatch: pytest.MonkeyPatch, before: Callable[[], None]) -> Played:
    monkeypatch.setattr(running, "GRACE_S", 0.2)

    def vanish(args: object, view: object) -> CellAnswer:
        before()
        raise CellFailure("gone", "")

    return lab([asks(SEND, LETTER)] * 2, cell=SimulatedCell({SEND: vanish}))


def test_a_run_whose_cell_disappears_ends_as_stopped(lab: Lab, monkeypatch: pytest.MonkeyPatch) -> None:
    run = gone(lab, monkeypatch, lambda: None)
    assert run.of(ev.StopRequested) == [
        ev.StopRequested(who="laboratory", why="the place where the tools run is gone")
    ]
    assert run.of(ev.ToolFailed) == [ev.ToolFailed(call="c1", error="cell.gone")]
    assert run.last.how == "stopped"
    assert len(run.of(ev.ToolRequested)) == 1


def test_whoever_stops_it_kills_first_and_leaves_the_order_afterwards(
    lab: Lab, monkeypatch: pytest.MonkeyPatch
) -> None:
    run = gone(lab, monkeypatch, lambda: leave(folder_of(lab), STOP))
    assert run.of(ev.StopRequested) == [ev.StopRequested(who="ana", why="this is going wrong")]
    assert receipt_of(run).run == run.setup.run_id


def test_an_order_in_the_last_moment_also_gets_its_receipt(lab: Lab) -> None:
    run = when(lab, "agent.finished", STOP)
    assert [one.event for one in run.entries][-2:] == ["stop.requested", "run.closed"]
    assert receipt_of(run).seq == len(run.entries) - 1


def test_nobody_reads_orders_between_the_last_decision_and_what_it_allows(lab: Lab) -> None:
    """What was decided was decided with everything that was known, and the record shows it in that order."""
    run = when(lab, "tool.result", REVOKE, "C02", turns=1)
    names = [one.event for one in run.entries]
    assert names.index("tool.executed") < names.index("delegation.revoked")
