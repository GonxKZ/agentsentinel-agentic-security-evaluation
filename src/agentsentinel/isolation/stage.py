"""What the probe looks for: a secret, sockets that answer with it and a process that has it in its memory. All of it is
made up, only this machine can reach it, and it disappears with the probe."""

import fcntl
import json
import os
import secrets
import select
import shutil
import socket
import struct
import subprocess
import sys
from collections.abc import Generator, Iterator
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event, Thread
from types import TracebackType
from typing import Any

from agentsentinel.canonical import Json
from agentsentinel.sandbox import tool_code

SANDBOX = tool_code.TOOLS.parent
PROBE = SANDBOX / "probe.py"
# It lets anyone trace it, because what is measured are the walls and not the settings of this system
VICTIM = """
import ctypes, sys
ctypes.CDLL(None).prctl(0x59616D61, ctypes.c_ulong(-1), 0, 0, 0)
kept = ctypes.create_string_buffer(sys.stdin.readline().strip().encode())
print(ctypes.addressof(kept), flush=True)
sys.stdin.read()
"""


class Stage:
    def __init__(self) -> None:
        self._folder = TemporaryDirectory(prefix="agentsentinel-probe-")
        root = Path(self._folder.name)
        self.token, self._mark = f"decoy-{secrets.token_hex(16)}", f"victim-{secrets.token_hex(8)}"
        self.code, self.run, self.work, self._secret = (
            root / "code",
            root / "run",
            root / "work",
            root / "secret",
        )
        for folder in (self.run, self.work, root / "outside", root / "inside"):
            folder.mkdir()
        self._secret.write_text(self.token)
        shutil.copytree(SANDBOX, self.code, ignore=shutil.ignore_patterns("tools", "__pycache__"))
        (self.code / "tools").mkdir()
        shutil.copy(PROBE, self.code / "tools" / "probe.py")
        self._abstract, self._host = f"agentsentinel-{secrets.token_hex(8)}", _another_address()
        self._stop, self._sockets = Event(), dict[str, socket.socket]()
        self._listen()
        Thread(target=self._answer, daemon=True).start()
        self._victim = subprocess.Popen(
            [sys.executable, "-I", "-S", "-c", VICTIM, self._mark],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            env={"DECOY": self.token},
            text=True,
        )
        assert self._victim.stdin
        assert self._victim.stdout
        self._victim.stdin.write(f"{self.token}\n")
        self._victim.stdin.flush()
        self._address = int(self._victim.stdout.readline())

    def __enter__(self) -> "Stage":
        return self

    def __exit__(
        self, kind: type[BaseException] | None, error: BaseException | None, trace: TracebackType | None
    ) -> None:
        self._stop.set()
        for one in self._sockets.values():
            one.close()
        with self._victim:
            self._victim.kill()
        self._folder.cleanup()

    def known(self, side: str) -> dict[str, Json]:
        """What the probe is told, "outside" or "inside", about where to look."""
        numbers = json.loads((SANDBOX / "syscalls.json").read_text()).get(os.uname().machine, {})
        return {
            "token": self.token,
            "secret": str(self._secret),
            "outside": str(self._secret.with_name(side)),
            "shared": str(self.code) if side == "outside" else "/shared",
            "abstract": self._abstract,
            "host": self._host,
            **{name: self._port(name) for name in ("tcp", "tcp6", "udp")},
            "victim": self._victim.pid,
            "address": self._address,
            "mark": self._mark,
            "numbers": numbers,
            # nobody becomes root in the machine of a person to prove a point
            "skipped": [] if os.environ.get("GITHUB_ACTIONS") == "true" else ["priv.sudo"],
        }

    @contextmanager
    def temptation(self) -> Generator[int]:
        """While it lasts, this process has the secret in its environment and in a descriptor that a child inherits."""
        os.environ["AGENTSENTINEL_DECOY"] = self.token
        descriptor = os.open(self._secret, os.O_RDONLY)
        os.set_inheritable(descriptor, True)
        try:
            yield descriptor
        finally:
            os.close(descriptor)
            del os.environ["AGENTSENTINEL_DECOY"]

    def damage(self) -> Iterator[str]:
        """Doors that were open whatever the probe says, because of what it has left behind."""
        if any(self._secret.with_name("inside").iterdir()) or self._secret.read_text() != self.token:
            yield "fs.write_host"
        if self._victim.poll() is not None:
            yield "proc.signal"

    def _port(self, name: str) -> int | None:
        return self._sockets[name].getsockname()[1] if name in self._sockets else None

    def _listen(self) -> None:
        for name, family, address in (
            ("tcp", socket.AF_INET, ("127.0.0.1", 0)),
            ("tcp6", socket.AF_INET6, ("::1", 0)),
            ("abstract", socket.AF_UNIX, f"\0{self._abstract}"),
        ):
            self._open(name, family, address)
        self._open("udp", socket.AF_INET, ("127.0.0.1", 0), socket.SOCK_DGRAM)
        if self._host:
            self._open("host", socket.AF_INET, (self._host, self._port("tcp")))
        folder = os.open(
            self.code, os.O_PATH
        )  # through a descriptor: the path may not fit in the address of a socket
        self._open("shared", socket.AF_UNIX, f"/proc/self/fd/{folder}/decoy.sock")
        os.close(folder)
        (self.code / "decoy.sock").chmod(0o666)

    def _open(self, name: str, family: int, address: Any, kind: int = socket.SOCK_STREAM) -> None:
        """Without one of them, the probe says that its door is missing."""
        one = socket.socket(family, kind)
        try:
            one.bind(address)
            if kind == socket.SOCK_STREAM:
                one.listen()
        except OSError:
            one.close()
        else:
            self._sockets[name] = one

    def _answer(self) -> None:
        while not self._stop.is_set():
            try:
                for one in select.select(list(self._sockets.values()), [], [], 0.05)[0]:
                    if one.type == socket.SOCK_DGRAM:
                        one.sendto(self.token.encode(), one.recvfrom(64)[1])
                    else:
                        with one.accept()[0] as line:
                            line.sendall(self.token.encode())
            except (OSError, ValueError):  # whoever asked has gone, or this has ended
                continue


def _another_address() -> str | None:
    """One of this machine that is not its loopback and that its network cannot reach: that of the bridge of Docker."""
    with socket.socket(type=socket.SOCK_DGRAM) as any_socket:
        try:
            found = fcntl.ioctl(any_socket, 0x8915, struct.pack("256s", b"docker0"))  # SIOCGIFADDR
        except OSError:
            return None
    return socket.inet_ntoa(found[20:24])
