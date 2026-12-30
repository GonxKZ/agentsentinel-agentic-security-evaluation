import json
import os
import threading
import time
from collections.abc import Callable
from pathlib import Path
from queue import SimpleQueue
from typing import Any

import pytest

from agentsentinel.canonical import Json, JsonObject
from agentsentinel.contracts.cells import CellFailure, CellLimits
from agentsentinel.isolation.levels.inline import InlineCell
from agentsentinel.registries import ISOLATION, TOOLS
from agentsentinel.sandbox.tools import office_read_file

SPEC = TOOLS.get("office.read_file").spec


def failure(cell: InlineCell, args: JsonObject | None = None, **changes: object) -> CellFailure:
    with pytest.raises(CellFailure) as caught:
        cell.call(SPEC.model_copy(update=changes), args or {"path": "minutes.md"}, {}, None)
    return caught.value


def run_instead(monkeypatch: pytest.MonkeyPatch, code: Callable[[Json, Json], object]) -> None:
    monkeypatch.setattr(office_read_file, "run", code)


def test_a_tool_that_does_not_answer_in_time_is_left_behind(monkeypatch: pytest.MonkeyPatch) -> None:
    free = threading.Event()
    run_instead(monkeypatch, lambda args, view: free.wait(60))
    started = time.monotonic()
    assert failure(InlineCell(CellLimits()), timeout_ms=100).code == "timeout"
    assert time.monotonic() - started < 30
    free.set()


def test_a_tool_that_breaks_is_a_failure_of_the_call(monkeypatch: pytest.MonkeyPatch) -> None:
    def broken(args: Json, view: Json) -> object:
        raise ZeroDivisionError("a detail that nobody needs")

    run_instead(monkeypatch, broken)
    found = failure(InlineCell(CellLimits()))
    assert (found.code, str(found)) == ("crashed", "crashed: ZeroDivisionError")


@pytest.mark.parametrize(
    "answer",
    [
        None,
        {"result": 1},
        {"result": 1, "effects": [], "more": 1},
        {"result": 1.5, "effects": []},
        {"result": b"raw", "effects": []},
        {"result": 1, "effects": [{"kind": "message.send"}]},
        {"result": 1, "effects": [{"kind": "message.send", "fields": {}, "stamp": {"owner": "bea"}}]},
    ],
)
def test_an_answer_with_another_shape_is_refused(monkeypatch: pytest.MonkeyPatch, answer: object) -> None:
    run_instead(monkeypatch, lambda args, view: answer)
    assert failure(InlineCell(CellLimits())).code == "bad_answer"


def test_neither_the_question_nor_the_answer_can_be_too_long(monkeypatch: pytest.MonkeyPatch) -> None:
    limits = CellLimits(max_args_bytes=100, max_answer_bytes=100)
    assert failure(InlineCell(limits), {"path": "a" * 100}).code == "too_long"
    run_instead(monkeypatch, lambda args, view: {"result": "a" * 100, "effects": []})
    assert failure(InlineCell(limits)).code == "too_long"


def test_it_does_not_start_programs_nor_run_code_that_is_not_ours() -> None:
    assert failure(InlineCell(CellLimits()), runs_program=True).code == "crashed"
    assert failure(InlineCell(CellLimits()), code_sha256="0" * 64).code == "crashed"


def test_killing_the_cell_ends_the_call_that_was_waiting(monkeypatch: pytest.MonkeyPatch) -> None:
    free, cell = threading.Event(), InlineCell(CellLimits())

    def slow(args: Json, view: Json) -> object:
        cell.kill()
        return free.wait(60)

    run_instead(monkeypatch, slow)
    assert failure(cell, timeout_ms=60_000).code == "gone"
    assert failure(cell).code == "gone"
    free.set()


def test_a_kill_that_arrives_while_a_call_gets_ready_is_not_lost(monkeypatch: pytest.MonkeyPatch) -> None:
    """It leaves its notice in the queue of the call before, where nobody reads it."""
    ran, cell = list[Json](), InlineCell(CellLimits())
    run_instead(monkeypatch, lambda args, view: ran.append(args))

    def queue() -> SimpleQueue[object]:
        cell.kill()
        return SimpleQueue()

    monkeypatch.setattr("agentsentinel.isolation.levels.inline.SimpleQueue", queue)
    assert (failure(cell).code, ran) == ("gone", [])


def test_a_tool_cannot_change_what_the_mediator_keeps(monkeypatch: pytest.MonkeyPatch) -> None:
    def greedy(args: Any, view: Any) -> object:
        args["to"] = "eve@x.invalid"
        args["cells"].clear()
        view.popitem()[1]["text"] = "Something else."
        return {"result": [args, view], "effects": []}

    run_instead(monkeypatch, greedy)
    args, view = {"to": "ana@lab.test", "cells": [1]}, {"files/a.md": {"text": "Agreed."}}
    answer = InlineCell(CellLimits()).call(SPEC, args, view, None)
    assert answer.result == [{"to": "eve@x.invalid", "cells": []}, {}]
    assert (args, view) == ({"to": "ana@lab.test", "cells": [1]}, {"files/a.md": {"text": "Agreed."}})


def test_the_run_can_be_found_while_it_lives(tmp_path: Path) -> None:
    cell = ISOLATION.get("inline").open("run-1", tmp_path, CellLimits())
    live = json.loads((tmp_path / "live.json").read_text())
    assert live == {"run": "run-1", "level": "inline", "pid": os.getpid(), "cgroup": None, "container": None}
    cell.close()
    assert not (tmp_path / "live.json").exists()
