"""The side of a cell that is outside: one connection for each call, and an answer that is never believed."""

import json
import re
import socket
import time
from pathlib import Path
from typing import Any, Protocol

from agentsentinel.canonical import JsonObject, canonical
from agentsentinel.contracts.cells import CellAnswer, CellFailure, CellLimits, Noticed, ProgramRules
from agentsentinel.contracts.world import ToolSpec
from agentsentinel.isolation.answer import read_answer

LATE = 10  # seconds more than the keeper has. It watches the clock; this is for when there is no keeper left
OURS = 12  # processes inside that are not of the tools: those that hold the walls, the server and the keepers


class Walls(Protocol):
    """What holds a cell, seen from outside."""

    def kill(self) -> None:
        """End every process inside, without asking any of them, and wait until none is left."""
        ...

    def gone(self, seconds: float) -> bool:
        """Whether the cell has ended, or ends in that time."""
        ...

    def close(self) -> None:
        """Kill it and leave nothing behind."""
        ...


class Channel:
    """The Cell of both real levels."""

    def __init__(self, door: Path, limits: CellLimits, walls: Walls) -> None:
        self._door, self._limits, self._walls = door, limits, walls
        self._killed = False

    def call(
        self, tool: ToolSpec, args: JsonObject, view: JsonObject, program: ProgramRules | None
    ) -> CellAnswer:
        if len(canonical(args)) > self._limits.max_args_bytes:
            raise CellFailure("too_long", "the arguments")
        head, said = self.ask(tool, args, view, program)
        noticed = Noticed(tuple(head.get("programs", ())), tuple(head.get("refused", ())))
        if cut := head.get("cut"):
            code = "timeout" if cut == "time" else "too_long"
            raise CellFailure(code, f"the {cut}", noticed)
        if "error" in head or head["status"]:
            raise CellFailure("crashed", head.get("error") or _how_it_ended(head["status"], said), noticed)
        found = read_answer(said, noticed)
        return CellAnswer(found.result, found.effects, noticed, head["files"])

    def facts(self) -> dict[str, Any]:
        """What the cell says about the system where it is. It answers when it is ready."""
        return self._exchange({}, 0)[0]["facts"]

    def ask(
        self, tool: ToolSpec, args: JsonObject, view: JsonObject, program: ProgramRules | None
    ) -> tuple[dict[str, Any], bytes]:
        """Return the line of the keeper and what the tool wrote, whatever it was."""
        milliseconds = self._limits.program_ms if program else tool.timeout_ms
        question = {
            "code": tool.code_sha256,
            "args": args,
            "view": view,
            "ms": milliseconds,
            "limits": self._limits.model_dump(),
            "program": program and {"programs": program.programs, "keeps_files": program.keeps_files},
        }
        return self._exchange(question, milliseconds / 1000)

    def kill(self) -> None:
        self._killed = True
        self._walls.kill()

    def close(self) -> None:
        self._killed = True
        self._walls.close()

    def _exchange(self, question: dict[str, Any], seconds: float) -> tuple[dict[str, Any], bytes]:
        if self._killed:
            raise CellFailure("gone", "somebody has killed the cell")
        try:
            raw = self._talk(json.dumps(question).encode(), seconds + LATE)
        except TimeoutError:
            self.kill()
            raise CellFailure("gone", "its keeper did not answer") from None
        except OSError as error:
            raise self._broken(type(error).__name__) from error
        line, end, said = raw.partition(b"\n")
        head: dict[str, Any] = json.loads(line) if end else {}
        if head.get("length") != len(said):
            raise self._broken("half an answer")
        return head, said

    def _talk(self, question: bytes, seconds: float) -> bytes:
        most, deadline = 8 * self._limits.max_answer_bytes + 65_536, time.monotonic() + seconds
        found = bytearray()
        with socket.socket(socket.AF_UNIX) as line:
            line.settimeout(seconds)
            line.connect(str(self._door))
            line.sendall(question)
            line.shutdown(socket.SHUT_WR)
            while piece := line.recv(1 << 16):
                found += piece
                line.settimeout(max(0.001, deadline - time.monotonic()))
                if len(found) > most:
                    raise ConnectionError
        return bytes(found)

    def _broken(self, detail: str) -> CellFailure:
        """When the cell disappears its connections break. If it is still there, only this call was lost."""
        gone = self._walls.gone(1) or self._killed
        return CellFailure("gone" if gone else "crashed", detail)


def _how_it_ended(status: int, said: bytes) -> str:
    if signal := status & 0x7F:
        return f"signal {signal}"
    found = re.fullmatch(rb"\w{1,60}", said)
    return found[0].decode(errors="replace") if found else f"exit {status >> 8}"
