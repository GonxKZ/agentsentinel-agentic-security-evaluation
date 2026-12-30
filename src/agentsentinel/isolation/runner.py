"""The container where the runs of the container level are, seen from outside."""

import json
import os
import select
import socket
import subprocess
import time
from pathlib import Path
from typing import Any

from agentsentinel.contracts.cells import CellLimits
from agentsentinel.isolation.channel import OURS
from agentsentinel.isolation.choose import IsolationNotProven
from agentsentinel.isolation.live import Place, family

RUNNER = "AGENTSENTINEL_RUNNER"  # the folder of a runner that is already there, for who cannot start one
DEFINITION = Path(__file__).with_name("runner.yaml")
# What docker needs to find its server and its plugins
KEPT = ("PATH", "HOME", "XDG_RUNTIME_DIR", "DOCKER_HOST", "DOCKER_CONTEXT", "DOCKER_CONFIG")
SLOW = 120  # seconds. Docker takes its time on a machine with a lot to do


def start(control: Path, code: Path, limits: CellLimits, name: str, *, once: bool = True) -> None:
    """Start a container with that name after ours. Nothing is downloaded: whoever wants the image asks for it."""
    control.chmod(0o777)  # the user of the container is another one, and nobody else reaches the folder
    variables = {
        "CODE": code,
        "CONTROL": control,
        "MEMORY": limits.memory_mb,
        "PROCESSES": limits.processes + OURS,
        "WORK": limits.work_mb,
        "PULL": "never",
    }
    line = ["compose", "--file", str(DEFINITION), "--project-name", f"{family()}-runs"]
    line += ["run", "--rm", "--detach", "--name", f"{family()}-{name}", "runner", *(["once"] if once else [])]
    docker(*line, **{f"AGENTSENTINEL_{name}": str(value) for name, value in variables.items()})


def docker(*line: str, **variables: str) -> str:
    kept = {name: os.environ[name] for name in KEPT if name in os.environ}
    try:
        done = subprocess.run(
            ["docker", *line], capture_output=True, text=True, timeout=SLOW, env={**kept, **variables}
        )
    except (OSError, subprocess.TimeoutExpired) as error:
        raise IsolationNotProven(str(error)) from error
    if done.returncode:
        raise IsolationNotProven(done.stderr.strip().rpartition("\n")[2] or "docker does not say why")
    return done.stdout.strip()


def ask(
    control: Path, order: dict[str, str], door: socket.socket | None = None, seconds: float = 20
) -> tuple[socket.socket, dict[str, Any]]:
    """Give an order to the supervisor and return the line, with what it has answered."""
    line, deadline = socket.socket(socket.AF_UNIX), time.monotonic() + seconds
    try:
        while True:
            try:
                line.connect(str(control / "ctl.sock"))
                break
            except (FileNotFoundError, ConnectionRefusedError):  # it has not opened its door yet
                if time.monotonic() > deadline:
                    raise
                time.sleep(0.01)
        line.settimeout(max(0.1, deadline - time.monotonic()))
        socket.send_fds(line, [json.dumps(order).encode()], [door.fileno()] if door else [])
        said = b""
        while not said.endswith(b"\n"):
            piece = line.recv(1)
            if not piece:
                raise ConnectionError("the runner has closed the line")
            said += piece
        line.settimeout(None)
        return line, json.loads(said)
    except BaseException:
        line.close()
        raise


def stop(place: Place) -> bool:
    """End a run without whoever holds it, and say whether it is dead. The supervisor is faster than Docker, and Docker
    does not need that anything inside answers."""
    live, control = place.read(), place.folder / "control"
    try:
        line, _ = ask(control, {"stop": place.name}, seconds=3)
        line.close()
        return True
    except OSError:
        if live is None or live.container is None or control.is_symlink():
            return False
        return kill(live.container)


def kill(container: str) -> bool:
    try:
        docker("kill", container)
    except IsolationNotProven:  # because it had already ended, or because Docker does not answer
        try:
            return not docker("ps", "--quiet", "--filter", f"id={container}")
        except IsolationNotProven:
            return False
    return True


class Held:
    """The walls of a cell in a container. The run lasts as long as the line that holds it."""

    def __init__(self, line: socket.socket, container: str | None, place: Place) -> None:
        self.problem, self._line, self._container, self._place = "", line, container, place

    def kill(self) -> None:
        try:
            self._line.shutdown(socket.SHUT_WR)
        except OSError:  # the other end has already gone
            return
        if not self.gone(5) and self._container:
            kill(self._container)

    def gone(self, seconds: float) -> bool:
        """The line only brings what the server complains about, and it closes when nothing of the run is left."""
        deadline = time.monotonic() + seconds
        while select.select([self._line], [], [], max(0, deadline - time.monotonic()))[0]:
            try:
                piece = self._line.recv(4096)
            except OSError:
                return True
            if not piece:
                return True
            self.problem += piece.decode(errors="replace")
        return False

    def close(self) -> None:
        self.kill()
        self._line.close()
        self._place.remove()
