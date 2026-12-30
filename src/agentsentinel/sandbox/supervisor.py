"""What runs in the container where the runs have their cells: a server for each run, in a session of its own.

    supervisor.py FOLDER [once]

It answers at FOLDER/ctl.sock. Each connection brings one line:

    {"start": NAME}  and a socket: from then on the calls of that run are answered there. The run lasts as long as this
                     connection, by where the server complains. The answer is {container, memory, processes}
    {"stop": NAME}   end that run without asking whoever holds it. The answer is {stopped}

With "once" it ends with its first run, and the container with it."""

import importlib.util
import json
import os
import select
import signal
import socket
import subprocess
import sys
import time
from contextlib import suppress
from pathlib import Path
from typing import Any

HERE, WORK = Path(__file__).parent, Path("/work")
LONGEST = 3600  # seconds that a run can last, whoever holds it
PATIENCE = 60  # seconds that somebody has to bring the first run


def _load_cell() -> Any:
    spec = importlib.util.spec_from_file_location("cell", HERE / "cell.py")
    assert spec
    assert spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class Run:
    def __init__(self, line: socket.socket, door: int, folder: Path) -> None:
        folder.mkdir(0o700)
        self.line, self.folder, self.deadline = line, folder, time.monotonic() + LONGEST
        self._server = subprocess.Popen(
            [sys.executable, "-I", "-S", str(HERE / "cell.py"), str(folder)],
            stdin=door,
            stdout=subprocess.DEVNULL,
            stderr=line.fileno(),
            cwd=folder,
            env={"LANG": "C.UTF-8"},
            start_new_session=True,
        )
        self.ended = os.pidfd_open(self._server.pid)

    def end(self) -> None:
        """Nobody can leave the session of the server, and once it is dead nobody opens new groups in it."""
        os.killpg(self._server.pid, signal.SIGKILL)
        deadline = time.monotonic() + 5
        while left := self._groups():
            for group in left:
                with suppress(ProcessLookupError):
                    os.killpg(group, signal.SIGKILL)
            if time.monotonic() > deadline:
                raise SystemExit("a run does not end")  # and with this the container does
            time.sleep(0.001)
        self._server.wait()
        os.close(self.ended)
        CELL.wipe(self.folder)
        self.line.close()

    def _groups(self) -> set[int]:
        found = set[int]()
        for entry in Path("/proc").iterdir():
            with suppress(OSError):
                if entry.name.isdigit():
                    state, _, group, session = (entry / "stat").read_text().rpartition(")")[2].split()[:4]
                    if int(session) == self._server.pid and state not in "ZX":
                        found.add(int(group))
        return found


class Supervisor:
    def __init__(self, folder: Path, once: bool) -> None:
        self._runs, self._once = dict[str, Run](), once
        self._door = socket.socket(socket.AF_UNIX)
        place = folder / "ctl.sock"
        place.unlink(missing_ok=True)
        self._door.bind(str(place))
        place.chmod(0o666)  # whoever holds the runs is another user, and nobody else reaches the folder
        self._door.listen()

    def serve(self) -> None:
        patience = time.monotonic() + PATIENCE
        while not (self._once and time.monotonic() > patience):
            descriptors = [one for run in self._runs.values() for one in (run.line.fileno(), run.ended)]
            ready = select.select([self._door, *descriptors], [], [], 1)[0]
            for name, run in list(self._runs.items()):
                # nothing else comes by the line of a run, so if there is something to read it has been closed
                if run.line.fileno() in ready or run.ended in ready or time.monotonic() > run.deadline:
                    self._runs.pop(name).end()
            if self._door in ready:
                self._listen_to(self._door.accept()[0])
            if self._runs:
                patience = float("inf")
            elif patience == float("inf"):
                patience = 0

    def _listen_to(self, line: socket.socket) -> None:
        line.settimeout(2)
        try:
            said, doors, _, _ = socket.recv_fds(line, 4096, 1)
            order: dict[str, str] = json.loads(said)
            if "start" in order:
                name = order["start"]
                self._runs[name] = Run(line, doors[0], WORK / name)
                os.close(doors[0])
                line.sendall(json.dumps(_about_this_container()).encode() + b"\n")
            else:
                run = self._runs.pop(order["stop"], None)
                if run:
                    run.end()
                line.sendall(json.dumps({"stopped": run is not None}).encode() + b"\n")
                line.close()
        except (
            OSError,
            ValueError,
            KeyError,
            IndexError,
        ):  # whoever asked has gone, or did not know how to ask
            line.close()


def _about_this_container() -> dict[str, str]:
    group = Path("/sys/fs/cgroup")
    return {
        "container": os.uname().nodename,
        "memory": (group / "memory.max").read_text().strip(),
        "processes": (group / "pids.max").read_text().strip(),
    }


CELL = _load_cell()

if __name__ == "__main__":
    Supervisor(Path(sys.argv[1]), once="once" in sys.argv[2:]).serve()
