"""The walls of a container, for where there is no bubblewrap or where the mediator is already in one: no network, a
supervisor inside, and the same layer that each tool puts on itself."""

import os
import socket
from pathlib import Path

from agentsentinel.canonical import Json
from agentsentinel.contracts.cells import Cell, CellFailure, CellLimits, Isolation, ProbeReport
from agentsentinel.contracts.live import LiveRun
from agentsentinel.isolation import runner
from agentsentinel.isolation.channel import OURS, Channel
from agentsentinel.isolation.choose import IsolationNotProven
from agentsentinel.isolation.live import Place
from agentsentinel.isolation.proof import LEAST, prove
from agentsentinel.sandbox import tool_code


class Container(Isolation):
    id = "container"
    publishable = True

    def __init__(self, code: Path = tool_code.TOOLS.parent) -> None:
        self._code = code

    def probe(self) -> ProbeReport:
        if (
            runner.RUNNER in os.environ
        ):  # who tries the doors outside is in a container too, and has many of them closed
            return prove(self.id, Container, {"runner": "already there"}, least=0)
        try:
            docker: Json = runner.docker("version", "--format", "{{.Server.Version}}")
        except IsolationNotProven:
            docker = None
        return prove(self.id, Container, {"docker": docker}, LEAST)

    def open(self, run_id: str, folder: Path, limits: CellLimits) -> Cell:
        place = Place.new(folder)
        control, ours = place.folder / "control", runner.RUNNER not in os.environ
        try:
            if ours:
                control.mkdir()
                runner.start(control, self._code, limits, place.name)
            else:
                control.symlink_to(os.environ[runner.RUNNER])
            with socket.socket(socket.AF_UNIX) as door:
                door.bind(str(place.door))
                door.listen(64)
                line, about = runner.ask(control, {"start": place.name}, door)
        except (IsolationNotProven, OSError) as error:
            place.remove()
            raise IsolationNotProven(f"there is no container for the cell: {error}") from error
        walls = runner.Held(line, about["container"] if ours else None, place)
        cell = Channel(place.door, limits, walls)
        try:
            _check(about, limits)
            cell.facts()
            place.publish(LiveRun(run=run_id, level=self.id, pid=os.getpid(), container=about["container"]))
        except (CellFailure, OSError) as error:
            cell.close()
            raise IsolationNotProven(f"the cell does not start: {walls.problem or error}") from error
        except IsolationNotProven:
            cell.close()
            raise
        return cell


def _check(about: dict[str, str], limits: CellLimits) -> None:
    """A runner that was already there has its own limits, for all of its runs together."""
    most = {"memory": limits.memory_mb << 20, "processes": limits.processes + OURS}
    for what, wanted in most.items():
        if not about[what].isdigit() or int(about[what]) > wanted:
            raise IsolationNotProven(
                f"the runner allows more {what} than this run: {about[what]} and not {wanted}"
            )


COMPONENTS = (Container(),)
