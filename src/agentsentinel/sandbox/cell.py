"""Runs the code of the tools inside a cell. It starts once for each run, with the socket where the mediator knocks as
its standard input and the folder to work in as its argument.

The server forks for each connection before reading it, so that a call never finds in its memory what another one asked
or answered. The child is the keeper of the call: it reads the question, forks the tool, hears what the kernel reports
about it, looks at the clock and ends whatever the tool has started. The tool never has the connection.

The question is a JSON object until the end of the stream. The answer is a line of JSON, which the keeper writes, and
then what the tool wrote, byte by byte."""

import errno
import hashlib
import importlib.util
import json
import os
import select
import shutil
import signal
import socket
import sys
import time
from collections.abc import Mapping
from contextlib import suppress
from pathlib import Path
from typing import Any, NoReturn

HERE = Path(__file__).parent
AT_ONCE = 8  # calls
PLACES = "/usr/local/bin:/usr/bin"  # where a program is looked for
# The kernel starts one of them with each program
LOADERS = (Path("/lib64/ld-linux-x86-64.so.2"), Path("/lib/ld-linux-aarch64.so.1"))
# No socket is ever created. These families do not leave the machine, and a library may try one without being asked
LOCAL = (socket.AF_UNIX, socket.AF_NETLINK, socket.AF_ALG)

type Head = dict[str, Any]


def _load_inner() -> Any:
    """The package does not exist here, and with -I Python does not look for modules next to this file."""
    spec = importlib.util.spec_from_file_location("inner", HERE / "inner.py")
    assert spec
    assert spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


inner = _load_inner()


def serve(door: socket.socket, work: str) -> NoReturn:
    """If a keeper dies, nobody watches its tool any more: then this ends, and everything inside with it."""
    files = [*HERE.glob("tools/[!_]*.py"), HERE / "probe.py"]
    code = {hashlib.sha256(text).hexdigest(): text for text in (path.read_bytes() for path in files)}
    keepers = dict[int, int]()  # by a descriptor that is ready when it ends
    while True:
        room = [door.fileno()] if len(keepers) < AT_ONCE else []
        for ready in select.select([*room, *keepers], [], [])[0]:
            if ready == door.fileno():
                with door.accept()[0] as connection:
                    keeper = _fork()
                    if keeper == 0:
                        _keep(connection, code, work)
                    if keeper:
                        keepers[os.pidfd_open(keeper)] = keeper
            else:
                os.close(ready)
                if os.waitpid(keepers.pop(ready), 0)[1]:
                    raise SystemExit("a keeper has died")


def _fork() -> int | None:
    """Nothing if there is no room for another process, because some call has used it all."""
    try:
        return os.fork()
    except OSError:
        return None


def _keep(connection: socket.socket, code: Mapping[str, bytes], work: str) -> NoReturn:
    with suppress(
        ConnectionError, json.JSONDecodeError
    ):  # the mediator has gone, perhaps while it was asking
        question = json.loads(b"".join(iter(lambda: connection.recv(1 << 16), b"")))
        head, said = _play(question, code.get(question["code"]), work) if "code" in question else _facts()
        connection.sendall(json.dumps({**head, "length": len(said)}).encode() + b"\n" + said)
    os._exit(0)


def _facts() -> tuple[Head, bytes]:
    system = os.uname()
    facts = {
        "kernel": system.release,
        "machine": system.machine,
        "python": sys.version.split()[0],
        "landlock": inner.landlock_version(),
    }
    return {"facts": facts}, b""


def _play(question: Any, code: bytes | None, work: str) -> tuple[Head, bytes]:
    if code is None:
        return {"error": "no tool of ours has that code"}, b""
    folder = Path(work, os.urandom(8).hex())  # the tools of other calls cannot guess it
    folder.mkdir(0o700)
    try:
        return _Call(question, folder).play(code)
    finally:
        wipe(folder)


class _Call:
    def __init__(self, question: Any, folder: Path) -> None:
        self.question, self.folder = question, folder
        self.rules, self.limits = question["program"], question["limits"]
        names: list[str] | None = self.rules and self.rules["programs"]
        found = (shutil.which(name, path=PLACES) for name in names or () if "/" not in name)
        self.listed = None if names is None else {Path(path).resolve() for path in found if path}
        self.programs, self.refused = set[str](), set[str]()
        self.said = bytearray()

    def play(self, code: bytes) -> tuple[Head, bytes]:
        inner.adopt_orphans()
        listener = inner.report(programs=bool(self.rules))
        reader, writer = os.pipe()
        tool = _fork()
        if tool is None:
            return {"error": "there is no room for another process"}, b""
        if tool == 0:
            self._become_the_tool(code, writer)
        with suppress(PermissionError):  # it has done it by itself, and has already started another program
            os.setpgid(tool, tool)
        os.close(writer)
        cut = self._watch(listener, reader, os.pidfd_open(tool))
        # nobody can leave the group, and its number is not free until we wait for it
        os.killpg(tool, signal.SIGKILL)
        status = _wait_for_all(tool)
        cut = cut or self._hear_out(reader)
        files = dict[str, str]()
        if status == 0 and not cut and self.rules and self.rules["keeps_files"]:
            kept = _texts(self.folder, self.limits["max_answer_bytes"])
            files, cut = kept or {}, "files" if kept is None else None
        noticed = {"programs": sorted(self.programs), "refused": sorted(self.refused)}
        return {"status": status, "cut": cut, "files": files, **noticed}, bytes(self.said)

    def _watch(self, listener: int, reader: int, ended: int) -> str | None:
        """Until the tool ends. Return why it has to be cut before, if it has to."""
        deadline = time.monotonic() + self.question["ms"] / 1000
        poll = select.poll()
        for descriptor in (listener, reader, ended):
            poll.register(descriptor, select.POLLIN)
        while (left := deadline - time.monotonic()) > 0:
            ready = dict(poll.poll(left * 1000))
            if listener in ready:
                self._answer(listener)
            elif ended in ready:
                return None
            if reader in ready:
                piece = os.read(reader, 1 << 16)
                self.said += piece
                if not piece:
                    poll.unregister(reader)
                if len(self.said) > self.limits["max_answer_bytes"]:
                    return "answer"
        return "time"

    def _hear_out(self, reader: int) -> str | None:
        """What was still in the pipe. Nobody is left who could write more."""
        while piece := os.read(reader, 1 << 16):
            self.said += piece
        return "answer" if len(self.said) > self.limits["max_answer_bytes"] else None

    def _answer(self, listener: int) -> None:
        """The kernel holds a system call of the tool until this says what to do with it."""
        notice = inner.next_notice(listener)
        if notice is None:
            return
        if notice.number == inner.NUMBERS["socket"]:
            if notice.args[0] & 0xFFFFFFFF not in LOCAL:
                self.refused.add("socket")
            inner.answer(listener, notice, errno.EPERM)
            return
        path = _path_at(notice.pid, notice.args[0])
        there = path is not None and path.exists()
        if path is None or (there and not self._may_start(path)):
            inner.answer(listener, notice, errno.EACCES)
        elif inner.answer(listener, notice) and there:
            self.programs.add(path.name)

    def _may_start(self, path: Path) -> bool:
        """Landlock has the last word: the tool could change the path while this looks at it. This tells what starts."""
        real = path.resolve()
        listed = real.is_relative_to("/usr") if self.listed is None else real in self.listed
        if not listed or not real.is_file() or not os.access(real, os.X_OK):
            return False
        with real.open("rb") as file:
            start = file.readline(256)
        words = start[2:].split() if start.startswith(b"#!") else []
        return not words or self._may_start(Path(os.fsdecode(words[0])))

    def _rights(self) -> dict[Path, int]:
        """What this call may open. There is no /proc: it would show how the machine outside is."""
        rights = {
            self.folder: inner.OWN,
            Path("/dev/null"): inner.READ_FILE | inner.WRITE_FILE,
            Path("/dev/zero"): inner.READ_FILE,
            Path("/dev/urandom"): inner.READ_FILE,
            Path("/etc/ld.so.cache"): inner.READ_FILE,
        }
        if self.listed is None:
            rights[Path("/usr")] = inner.READ | (inner.EXECUTE if self.rules else 0)
        else:  # a program that can be read could be started by the loader, which has to be allowed
            for place in (*Path("/usr").iterdir(), *Path("/usr/local").iterdir()):
                if place.is_dir() and place.name not in ("bin", "sbin", "games", "local"):
                    rights[place] = inner.READ
            rights |= dict.fromkeys((*LOADERS, *self.listed), inner.EXECUTE | inner.READ_FILE)
        return {path: allowed for path, allowed in rights.items() if path.exists()}

    def _become_the_tool(self, code: bytes, writer: int) -> NoReturn:
        said, status = b"", 1
        try:
            os.setpgid(0, 0)
            nowhere = os.open("/dev/null", os.O_RDWR)
            for standard in (0, 1, 2):
                os.dup2(nowhere, standard)
            os.dup2(writer, 3, inheritable=False)
            os.closerange(4, 1 << 16)
            # when there is no memory left, this goes first
            Path("/proc/self/oom_score_adj").write_text("1000")
            os.chdir(self.folder)
            os.environ.clear()
            os.environ.update(PATH=PLACES, HOME=str(self.folder), TMPDIR=str(self.folder), LANG="C.UTF-8")
            inner.limit(self.limits["descriptors"], self.limits["work_mb"] << 20)
            inner.landlock(self._rights())
            inner.allow_only(programs=bool(self.rules))
            place = dict[str, Any](__name__="tool")
            exec(compile(code, "tool.py", "exec"), place)  # nosec B102: this is what the cell is for
            answer = place["run"](self.question["args"], self.question["view"])
            said, status = json.dumps(answer, ensure_ascii=False).encode(errors="surrogatepass"), 0
        except BaseException as error:  # noqa: BLE001
            said = type(error).__name__.encode()
        finally:
            with suppress(OSError):
                while said:
                    said = said[os.write(3, said) :]
            os._exit(status)


def _wait_for_all(tool: int) -> int:
    """Return how the tool ended, once nothing of what it started is left."""
    found = 0
    while True:
        try:
            pid, status = os.waitpid(-1, 0)
        except ChildProcessError:
            return found
        if pid == tool:
            found = status


def _path_at(pid: int, address: int) -> Path | None:
    """The path that a process has written in its memory, or nothing if it cannot be read."""
    found = b""
    try:
        with Path(f"/proc/{pid}/mem").open("rb", buffering=0) as memory:
            while b"\0" not in found and len(found) < 4096:
                memory.seek(address + len(found))
                found += memory.read(4096 - (address + len(found)) % 4096) or b"\0"
        return Path(f"/proc/{pid}/cwd").readlink() / os.fsdecode(found.partition(b"\0")[0])
    except (OSError, OverflowError, ValueError):
        return None


def _texts(folder: Path, most: int) -> dict[str, str] | None:
    """The text files that the tool has left, by their path, or nothing if they are too much to tell."""
    found, pending = dict[str, str](), [folder]
    while pending:
        try:
            for path in pending.pop().iterdir():
                name, text = os.fsencode(path.relative_to(folder)), b""
                if path.is_symlink():
                    pass
                elif path.is_dir():
                    path.chmod(0o700)
                    pending.append(path)
                elif path.is_file():
                    path.chmod(0o600)
                    with path.open("rb") as file:
                        text = file.read(most + 1)
                    if b"\0" in text:  # what grep would call binary
                        text = b""
                    else:
                        with suppress(UnicodeDecodeError):
                            found[name.decode()] = text.decode()
                most -= len(name) + len(text)
                if most < 0:
                    return None
        except OSError:  # so deep that its path does not fit
            return None
    return found


def wipe(folder: Path) -> None:
    """Delete it all, also what is too deep for its path to fit or was closed with fchmod: each thing goes up to a
    folder of ours before it is deleted."""
    pile, count = folder.with_suffix(".wipe"), 0
    pile.mkdir(0o700)
    _move(folder, pile / "0")
    pending = [pile / "0"]
    while pending:
        path = pending.pop()
        if path.is_symlink() or not path.is_dir():
            path.unlink()
            continue
        for inside in path.iterdir():
            count += 1
            _move(inside, pile / str(count))
            pending.append(pile / str(count))
        path.rmdir()
    pile.rmdir()


def _move(path: Path, place: Path) -> None:
    if path.is_dir() and not path.is_symlink():
        path.chmod(0o700)  # it has to be open to be moved, and to be read afterwards
    path.rename(place)


if __name__ == "__main__":
    if (version := inner.landlock_version()) < inner.LANDLOCK:
        raise SystemExit(f"Landlock {inner.LANDLOCK} is needed (Linux 6.12), and this kernel has {version}")
    serve(socket.socket(fileno=os.dup(0)), sys.argv[1])
