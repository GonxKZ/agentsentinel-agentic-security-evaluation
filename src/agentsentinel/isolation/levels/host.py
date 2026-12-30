"""The walls of Linux, without containers: a control group of systemd, bubblewrap, and the layer that each tool puts on
itself inside."""

import os
import socket
import subprocess
from collections.abc import Sequence
from pathlib import Path
from threading import Event, Thread

from agentsentinel.contracts.cells import Cell, CellFailure, CellLimits, Isolation, ProbeReport
from agentsentinel.contracts.live import LiveRun
from agentsentinel.isolation.channel import OURS, Channel
from agentsentinel.isolation.choose import IsolationNotProven
from agentsentinel.isolation.live import CGROUPS, Place, family, kill_group
from agentsentinel.isolation.proof import prove
from agentsentinel.sandbox import tool_code

LONGEST = 3600  # seconds. A cell that nobody closes ends by itself
KEPT = ("PATH", "XDG_RUNTIME_DIR", "DBUS_SESSION_BUS_ADDRESS")  # what systemd-run needs to find its manager


class Scope:
    """The walls of a cell. bubblewrap dies with the thread that starts it, so that one lives as long as the cell."""

    def __init__(self, line: Sequence[str], door: socket.socket, place: Place) -> None:
        self.pid, self.group, self.problem = 0, None, ""
        self._place, self._started, self._ended = place, Event(), Event()
        Thread(target=self._hold, args=(line, door), daemon=True).start()
        self._started.wait()

    def _hold(self, line: Sequence[str], door: socket.socket) -> None:
        kept = {name: os.environ[name] for name in KEPT if name in os.environ}
        try:
            with subprocess.Popen(
                line,
                stdin=door.fileno(),
                stdout=subprocess.DEVNULL,
                stderr=subprocess.PIPE,
                env={**kept, "LANG": "C.UTF-8"},
                start_new_session=True,  # a Ctrl-C is for the mediator, which knows how to close the cell
            ) as process:
                self.pid = process.pid
                self._started.set()
                assert process.stderr
                self.problem = process.stderr.read().decode(errors="replace").strip()
        except OSError as error:
            self.problem = str(error)
        self._ended.set()
        self._started.set()

    def find_group(self) -> str:
        """Ask only when the cell has answered, because systemd-run enters its group before it starts bubblewrap."""
        path = Path(f"/proc/{self.pid}/cgroup").read_text().strip().rpartition("::")[2]
        self.group = CGROUPS / path.lstrip("/")
        return str(self.group)

    def kill(self) -> None:
        if self.group:
            kill_group(self.group)
        elif self.pid and not self._ended.is_set():
            os.kill(self.pid, 9)
        self._ended.wait(5)

    def gone(self, seconds: float) -> bool:
        return self._ended.wait(seconds)

    def close(self) -> None:
        self.kill()
        self._place.remove()


class Host(Isolation):
    id = "host"
    publishable = True

    def __init__(self, code: Path = tool_code.TOOLS.parent) -> None:
        self._code = code

    def probe(self) -> ProbeReport:
        return prove(self.id, Host, {"bubblewrap": _version("bwrap"), "systemd": _version("systemd-run")})

    def open(self, run_id: str, folder: Path, limits: CellLimits) -> Cell:
        place = Place.new(folder)
        with socket.socket(socket.AF_UNIX) as door:
            door.bind(str(place.door))
            door.listen(64)
            scope = Scope(self._line(place, limits), door, place)
        cell = Channel(place.door, limits, scope)
        try:
            cell.facts()
            place.publish(LiveRun(run=run_id, level=self.id, pid=scope.pid, cgroup=scope.find_group()))
        except (CellFailure, OSError) as error:
            cell.close()
            raise IsolationNotProven(f"the cell does not start: {scope.problem or error}") from error
        return cell

    def _line(self, place: Place, limits: CellLimits) -> list[str]:
        name = family()
        properties = {
            "MemoryMax": f"{limits.memory_mb}M",
            "MemorySwapMax": 0,
            "TasksMax": limits.processes + OURS,
            "CPUQuota": "100%",
            "OOMPolicy": "continue",  # only the tool that has used the memory ends, and not the calls next to it
            "RuntimeMaxSec": LONGEST,
            "TimeoutStopSec": 1,
        }
        scope = ["systemd-run", "--user", "--scope", "--quiet", "--collect", f"--slice={name}.slice"]
        scope += [
            f"--unit={name}-{place.name}.scope",
            *(f"--property={k}={v}" for k, v in properties.items()),
        ]
        system = ["--ro-bind", "/usr", "/usr", "--ro-bind-try", "/etc/alternatives", "/etc/alternatives"]
        for link in ("bin", "lib", "lib64"):
            system += ["--symlink", f"usr/{link}", f"/{link}"]
        walls = ["bwrap", "--unshare-all", "--unshare-user", "--disable-userns", "--assert-userns-disabled"]
        walls += [
            "--die-with-parent",
            "--new-session",
            "--cap-drop",
            "ALL",
            "--uid",
            "65534",
            "--gid",
            "65534",
        ]
        walls += ["--hostname", "sandbox", "--clearenv", "--setenv", "LANG", "C.UTF-8"]
        walls += [*system, "--proc", "/proc", "--dev", "/dev", "--ro-bind", str(self._code), "/shared"]
        walls += ["--perms", "0700", "--size", str(limits.work_mb << 20), "--tmpfs", "/work"]
        walls += ["--remount-ro", "/", "--chdir", "/work"]
        return [*scope, "--", *walls, "/usr/bin/python3", "-I", "-S", "/shared/cell.py", "/work"]


def _version(program: str) -> str | None:
    """As in "bubblewrap 0.11.1" and "systemd 259 (259.9)"."""
    try:
        said = subprocess.run([program, "--version"], capture_output=True, text=True, timeout=10).stdout
    except OSError:
        return None
    return said.split()[1]


COMPONENTS = (Host(),)
