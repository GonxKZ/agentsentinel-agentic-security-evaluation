"""No isolation at all: the code of a tool runs in this process. For tests and for the demonstration."""

import json
import os
from collections.abc import Callable
from importlib import import_module
from pathlib import Path
from queue import Empty, SimpleQueue
from threading import Thread

from pydantic import ValidationError

from agentsentinel.canonical import Json, JsonObject, NotCanonical, canonical
from agentsentinel.contracts.base import Model
from agentsentinel.contracts.cells import (
    Cell,
    CellAnswer,
    CellFailure,
    CellLimits,
    Isolation,
    ProbeReport,
    ProgramRules,
)
from agentsentinel.contracts.live import LiveRun
from agentsentinel.contracts.world import Effect, ToolSpec
from agentsentinel.sandbox.tool_code import module_of

type Code = Callable[[Json, Json], Json]
type Answers = SimpleQueue[Json | CellFailure]


class Proposed(Model):
    """An effect as the code of a tool writes it. It has no stamp: only the mediator says whose a thing is."""

    kind: str
    fields: JsonObject


class Written(Model):
    result: Json
    effects: tuple[Proposed, ...]


class InlineCell:
    """Each call has its own thread, because a call has to end on time even if its code does not. The thread of one that
    did not end is left behind: there is no way to stop it from here, and that is why this level is not published."""

    def __init__(self, limits: CellLimits, live: Path | None = None) -> None:
        self._limits, self._live, self._gone = limits, live, False
        self._answers: Answers = SimpleQueue()

    def call(
        self, tool: ToolSpec, args: JsonObject, view: JsonObject, program: ProgramRules | None
    ) -> CellAnswer:
        self._answers = SimpleQueue()
        if self._gone:  # asked once the queue is there, because from now on kill() leaves its notice in it
            raise CellFailure("gone", "somebody killed the cell")
        if tool.runs_program:
            raise CellFailure("crashed", "this level does not start programs")
        if len(canonical(args)) > self._limits.max_args_bytes:
            raise CellFailure("too_long", "the arguments")
        Thread(target=_run, args=(_code(tool), args, view, self._answers), daemon=True).start()
        try:
            answer = self._answers.get(timeout=tool.timeout_ms / 1000)
        except Empty:
            raise CellFailure("timeout", f"no answer in {tool.timeout_ms} ms") from None
        if isinstance(answer, CellFailure):
            raise answer
        return self._read(answer)

    def kill(self) -> None:
        self._gone = True
        self._answers.put(CellFailure("gone", "somebody killed the cell"))

    def close(self) -> None:
        if self._live:
            self._live.unlink(missing_ok=True)

    def _read(self, answer: Json) -> CellAnswer:
        try:
            raw = canonical(answer)
            if len(raw) > self._limits.max_answer_bytes:
                raise CellFailure("too_long", "the answer")
            written = Written.model_validate_json(raw)
        except (NotCanonical, ValidationError) as error:
            raise CellFailure("bad_answer", type(error).__name__) from error
        return CellAnswer(
            written.result, tuple(Effect(kind=e.kind, fields=e.fields) for e in written.effects)
        )


def _code(tool: ToolSpec) -> Code:
    try:
        return import_module(f"agentsentinel.sandbox.tools.{module_of(tool.code_sha256)}").run
    except LookupError as error:
        raise CellFailure("crashed", str(error)) from error


def _run(code: Code, args: JsonObject, view: JsonObject, answers: Answers) -> None:
    try:  # the code gets copies, so that it cannot change what the mediator keeps
        answers.put(code(json.loads(canonical(args)), json.loads(canonical(view))))
    except Exception as error:  # noqa: BLE001
        answers.put(CellFailure("crashed", type(error).__name__))


class Inline(Isolation):
    id = "inline"
    publishable = False

    def probe(self) -> ProbeReport:
        """There is nothing to prove: everything is open."""
        return ProbeReport(level=self.id, facts={}, checks={}, controls=())

    def open(self, run_id: str, folder: Path, limits: CellLimits) -> Cell:
        live = folder / "live.json"
        live.write_text(LiveRun(run=run_id, level=self.id, pid=os.getpid()).model_dump_json())
        return InlineCell(limits, live)


COMPONENTS = (Inline(),)
