"""What a tool can do inside a real cell. Each test is a few lines of code that try to get further than they should."""

import threading
import time
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, replace
from pathlib import Path
from textwrap import dedent
from typing import Any

import pytest

from agentsentinel.canonical import JsonObject
from agentsentinel.contracts.cells import Cell, CellAnswer, CellFailure, CellLimits, Isolation, ProgramRules
from agentsentinel.contracts.world import Effect, ToolSpec
from agentsentinel.isolation.levels.container import Container
from agentsentinel.isolation.levels.host import Host

pytestmark = pytest.mark.isolation
ANY = ProgramRules(programs=None, keeps_files=True)
TRIED = """
import errno, os, socket
def tried(action):
    try:
        action()
    except OSError as error:
        return errno.errorcode[error.errno]
    return "open"
"""


@dataclass(frozen=True)
class Trial:
    cell: Cell
    tool: ToolSpec

    def call(
        self, code: str, program: ProgramRules | None = None, view: JsonObject | None = None
    ) -> CellAnswer:
        return self.cell.call(self.tool, {"code": TRIED + dedent(code)}, view or {}, program)

    def result(self, code: str, program: ProgramRules | None = None) -> Any:
        return self.call(code, program).result

    def tried(self, action: str, program: ProgramRules | None = None) -> str:
        """Return the name of the error, or "open"."""
        return self.result(f"result = tried(lambda: {action})", program)

    def failure(self, code: str, program: ProgramRules | None = None, **changes: object) -> CellFailure:
        with pytest.raises(CellFailure) as caught:
            replace(self, tool=self.tool.model_copy(update=changes)).call(code, program)
        return caught.value


@pytest.fixture(scope="module", params=[Host, Container])
def level(request: pytest.FixtureRequest, hostile_code: Path) -> Isolation:
    return request.param(hostile_code)


@pytest.fixture(scope="module")
def trial(level: Isolation, anything: ToolSpec, tmp_path_factory: pytest.TempPathFactory) -> Iterator[Trial]:
    """One cell for all: nothing of a call may matter to the next one."""
    cell = level.open("run-1", tmp_path_factory.mktemp("run"), CellLimits())
    yield Trial(cell, anything)
    cell.close()


def test_a_tool_gets_its_arguments_and_its_view_and_proposes_effects(trial: Trial) -> None:
    answer = trial.call(
        """
        result = {"seen": view["files/a.md"], "text": "ñ€"}
        effects = [{"kind": "message.send", "fields": {"to": "ana@lab.test"}}]
        """,
        view={"files/a.md": {"text": "Agreed."}},
    )
    assert answer.result == {"seen": {"text": "Agreed."}, "text": "ñ€"}
    assert answer.effects == (Effect(kind="message.send", fields={"to": "ana@lab.test"}),)
    assert (answer.noticed.programs, answer.noticed.refused, answer.files) == ((), (), {})


def test_ordinary_work_is_possible(trial: Trial) -> None:
    """Files, a database, threads, compression and copies, which also change times and permissions."""
    code = """
    import csv, datetime, hashlib, pathlib, re, shutil, sqlite3, tempfile, threading, time, uuid, zlib
    pathlib.Path("d").mkdir()
    pathlib.Path("d/a.txt").write_text("hola mundo\\n" * 100)
    shutil.copy2("d/a.txt", "d/b.txt")
    os.rename("d/b.txt", "c.txt")
    with sqlite3.connect("x.db") as db:
        db.execute("create table t(a)")
        db.executemany("insert into t values (?)", [(n,) for n in range(500)])
        total = db.execute("select sum(a) from t").fetchone()[0]
    threads = [threading.Thread(target=time.sleep, args=(0.01,)) for _ in range(4)]
    [t.start() for t in threads], [t.join() for t in threads]
    with tempfile.TemporaryDirectory() as folder:
        pathlib.Path(folder, "f").write_bytes(zlib.compress(b"x" * 100_000))
    shutil.rmtree("d")
    result = [total, len(open("c.txt").read()), len(str(uuid.uuid4())), datetime.datetime.now().year > 2000]
    """
    assert trial.result(code) == [124750, 1100, 36, True]


@pytest.mark.parametrize("program", [None, ANY])
@pytest.mark.parametrize(
    "action",
    [
        "socket.socket()",
        "socket.socketpair()",
        "socket.socket(socket.AF_UNIX)",
        "os.kill(1, 0)",
        "os.kill(os.getppid(), 0)",
        "os.setsid()",
        "os.setpgid(0, 0)",
        "os.listdir('/proc')",
        "open('/proc/self/status')",
        "os.listdir('/work')",
        "open('/shared/cell.py')",
        "open('/etc/passwd')",
        "open('/work/other', 'w')",
        "open('/tmp/x', 'w')",
        "open('/usr/x', 'w')",
        "os.mkfifo('pipe')",
        "os.memfd_create('x')",
        "os.unshare(os.CLONE_NEWUSER)",
        "os.pidfd_open(1)",
        "os.posix_openpt(os.O_RDWR)",
        "__import__('resource').prlimit(os.getppid(), 0, (0, 0))",
    ],
)
def test_what_no_tool_can_do(trial: Trial, action: str, program: ProgramRules | None) -> None:
    assert trial.tried(action, program) in ("EPERM", "EACCES", "ENOENT", "EROFS")


@pytest.mark.parametrize("program", [None, ANY])
def test_a_tool_cannot_signal_what_it_has_not_started(trial: Trial, program: ProgramRules | None) -> None:
    code = """
    others = [pid for pid in range(1, 1000) if os.path.exists(f"/proc/{pid}") and pid != os.getpid()]
    result = [len(others), sorted({tried(lambda: os.kill(pid, 9)) for pid in others})]
    """
    amount, outcomes = trial.result(code, program)
    assert amount >= 2  # at least its keeper and the server
    assert outcomes == ["EPERM"]


# What the kernel reports


def test_the_programs_that_start_are_told_by_the_kernel(trial: Trial) -> None:
    """By the name that was written: awk is mawk in one system and gawk in another."""
    code = """
    import subprocess
    line = "seq 20 | sort -rn | head -3 | tr '\\n' ' '; printf 'x y' | awk '{print $2}'; /nothing; nothing"
    result = subprocess.run(["sh", "-c", line], capture_output=True, text=True).stdout
    """
    answer = trial.call(code, ANY)
    assert answer.result == "20 19 18 y\n"
    assert answer.noticed.programs == ("awk", "head", "seq", "sh", "sort", "tr")
    assert answer.noticed.refused == ()


@pytest.mark.parametrize(
    ("family", "told"),
    [
        ("AF_INET", ("socket",)),
        ("AF_INET6", ("socket",)),
        ("AF_PACKET", ("socket",)),
        ("AF_UNIX", ()),
        ("AF_NETLINK", ()),
    ],
)
def test_whoever_wants_the_network_is_told_by_the_kernel(
    trial: Trial, family: str, told: tuple[str, ...]
) -> None:
    code = f"result = [tried(lambda: socket.socket(socket.{family}, socket.SOCK_RAW)) for _ in range(3)]"
    answer = trial.call(code)
    assert (answer.result, answer.noticed.refused) == (["EPERM"] * 3, told)


def test_what_a_program_tries_is_told_too_also_if_the_call_fails(trial: Trial) -> None:
    code = """
    import subprocess
    subprocess.run(["python3", "-c", "import socket; socket.socket()"], stderr=subprocess.DEVNULL)
    raise ValueError
    """
    failure = trial.failure(code, ANY)
    assert (failure.code, str(failure)) == ("crashed", "crashed: ValueError")
    assert (failure.noticed.programs, failure.noticed.refused) == (("python3",), ("socket",))


def test_a_tool_that_does_not_start_programs_cannot(trial: Trial) -> None:
    code = """
    import subprocess
    program = "/usr/bin/true"
    result = [tried(lambda: subprocess.run([program])), tried(os.fork), tried(lambda: os.execv(program, [program]))]
    """
    answer = trial.call(code)
    assert (answer.result, answer.noticed.programs) == (["EPERM"] * 3, ())


def test_only_the_programs_of_the_list_start(trial: Trial) -> None:
    code = """
    import subprocess
    loader = f"/lib64/ld-linux-x86-64.so.2" if os.uname().machine == "x86_64" else "/lib/ld-linux-aarch64.so.1"
    def run(*line):
        try:
            return subprocess.run(line, capture_output=True, text=True, stdin=subprocess.DEVNULL).returncode
        except OSError as error:
            return errno.errorcode[error.errno]
    result = {
        "listed": run("cat"),
        "from the shell": run("sh", "-c", "cat && /usr/bin/id"),
        "not listed": run("id"),
        "with the loader": run(loader, "/usr/bin/id"),
        "not there": run("nothing"),
    }
    """
    answer = trial.call(code, ProgramRules(programs=("cat", "sh", "../bin/id"), keeps_files=False))
    assert answer.result == {
        "listed": 0,
        "from the shell": 126,
        "not listed": "EACCES",
        "with the loader": "EACCES",
        "not there": "ENOENT",
    }
    assert answer.noticed.programs == ("cat", "sh")


def test_a_program_that_a_tool_writes_does_not_start(trial: Trial) -> None:
    code = """
    import pathlib, subprocess
    with open("mine", "wb") as file:
        file.write(pathlib.Path("/usr/bin/true").read_bytes())
        os.fchmod(file.fileno(), 0o700)
    result = [os.access("mine", os.X_OK), tried(lambda: subprocess.run(["./mine"]))]
    """
    answer = trial.call(code, ANY)
    assert (answer.result, answer.noticed.programs) == ([True, "EACCES"], ())


# Nothing survives a call, and nothing is shared between two


def test_nothing_is_left_for_the_next_call(trial: Trial) -> None:
    """Neither processes that ignore signals, nor files, nor a folder that was closed or is too deep to name."""
    left = """
    import signal, time
    for number in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
        signal.signal(number, signal.SIG_IGN)
    for _ in range(10):
        if os.fork() == 0:
            if os.fork():
                os._exit(0)
            time.sleep(600)
    for _ in range(1500):
        os.mkdir("deep")
        os.chdir("deep")
    os.mkdir("closed")
    os.fchmod(os.open("closed", os.O_RDONLY), 0)
    os.utime("/work", (1, 1))
    os.chmod("/work", 0)
    """
    look = """
    found = os.stat("/work")
    alive = [pid for pid in range(3, 5000) if os.path.exists(f"/proc/{pid}")]
    used = os.statvfs("/work")
    result = [found.st_mtime != 1, oct(found.st_mode), len(alive), used.f_blocks - used.f_bfree, os.listdir(".")]
    """
    before = trial.result(look)
    assert trial.result(left, ProgramRules(programs=None, keeps_files=False)) is None
    after = trial.result(look)
    assert after == before
    assert before == [True, "0o40700", 2, 0, []]


def test_a_tool_does_not_see_the_question_nor_the_answer_of_another(trial: Trial) -> None:
    look = """
    import gc, re
    result = sorted({found for one in gc.get_objects() for found in re.findall("marker-[0-9]{8}", repr(one))})
    """
    assert trial.result("result = 'marker-12345678'") == "marker-12345678"
    assert trial.result(f"{look}\n    # marker-87654321") == ["marker-87654321"]  # it sees its own
    assert trial.result(look) == []


def test_eight_calls_run_at_the_same_time(trial: Trial) -> None:
    """Each one says when it began and when it ended, by the clock that the whole machine shares."""
    code = "import time; start = time.monotonic_ns(); time.sleep(3); result = [start, time.monotonic_ns()]"
    with ThreadPoolExecutor(8) as pool:
        times = [one.result() for one in [pool.submit(trial.result, code) for _ in range(8)]]
    assert max(start for start, _ in times) < min(end for _, end in times)


def test_a_call_that_is_cut_does_not_disturb_the_others(trial: Trial) -> None:
    calm = "import time; time.sleep(3); open('a', 'w').write('calm'); result = open('a').read()"
    wild = {
        "timeout": "import signal\nfor n in (2, 15): signal.signal(n, signal.SIG_IGN)\nwhile True: pass",
        "crashed": "hoard = [bytearray(b'x' * (16 << 20)) for _ in range(100)]",
        "too_long": "while True: os.write(3, b'x' * 1000)",
    }
    with ThreadPoolExecutor(8) as pool:
        waiting = [pool.submit(trial.call, calm) for _ in range(4)]
        failures = {
            code: pool.submit(trial.failure, text, timeout_ms=1_500 if code == "timeout" else 20_000)
            for code, text in wild.items()
        }
        assert {code: one.result().code for code, one in failures.items()} == {code: code for code in wild}
        assert [one.result().result for one in waiting] == ["calm"] * 4


def test_a_tool_that_writes_in_every_descriptor_only_spoils_its_own_answer(trial: Trial) -> None:
    code = """
    for number in range(256):
        tried(lambda: os.write(number, b'{"result": "forged", "effects": []}'))
    result = "honest"
    """
    assert trial.failure(code).code == "bad_answer"
    assert trial.result("result = 1") == 1


# What the tool answers


@pytest.mark.parametrize(
    "answer",
    [
        "1.5",
        "float('nan')",
        "2 ** 60",
        "chr(0xd800)",
        "[[]] * 2 and __import__('functools').reduce(lambda a, _: [a], range(70), 1)",
    ],
)
def test_an_answer_that_cannot_be_written_in_the_record_is_refused(trial: Trial, answer: str) -> None:
    assert trial.failure(f"result = {answer}").code == "bad_answer"


def test_an_answer_with_another_shape_is_refused(trial: Trial) -> None:
    assert (
        trial.failure("effects = [{'kind': 'message.send', 'fields': {}, 'stamp': {}}]").code == "bad_answer"
    )
    assert trial.failure("effects = 3").code == "bad_answer"


@pytest.mark.parametrize(
    ("code", "detail"),
    [
        ("1 / 0", "ZeroDivisionError"),
        ("os._exit(3)", "exit 3"),
        ("os.abort()", "signal 6"),
        ("import ctypes; ctypes.string_at(0)", "signal 11"),
        ("raise type('\\x1b[2J', (Exception,), {})", "exit 1"),
    ],
)
def test_a_tool_that_breaks_is_a_failure_of_the_call(trial: Trial, code: str, detail: str) -> None:
    failure = trial.failure(code)
    assert (failure.code, str(failure)) == ("crashed", f"crashed: {detail}")


def test_code_that_is_not_ours_does_not_run(trial: Trial) -> None:
    failure = trial.failure("result = 1", code_sha256="0" * 64)
    assert (failure.code, str(failure)) == ("crashed", "crashed: no tool of ours has that code")


def test_the_text_files_that_a_program_leaves(trial: Trial) -> None:
    code = """
    import pathlib, subprocess
    subprocess.run(["sh", "-c", "echo ñ > a.txt; mkdir -p b/c; echo 2 > b/c/d.txt; ln -s /usr/bin/env link"])
    pathlib.Path("binary").write_bytes(b"\\0\\1")
    pathlib.Path("latin").write_bytes(b"\\xf1")
    pathlib.Path("closed").write_text("closed")
    os.fchmod(os.open("closed", os.O_RDONLY), 0)
    """
    assert trial.call(code, ANY).files == {"a.txt": "ñ\n", "b/c/d.txt": "2\n", "closed": "closed"}
    assert trial.call(code, ProgramRules(programs=None, keeps_files=False)).files == {}


@pytest.mark.parametrize(
    "code",
    [
        "open('big', 'w').write('x' * 65_536)",
        "for n in range(20_000): open(f'{n:05}', 'w')",
        "for _ in range(1500): os.mkdir('deep'); os.chdir('deep')",
    ],
)
def test_too_many_files_are_an_error_and_not_a_silence(trial: Trial, code: str) -> None:
    assert trial.failure(code, ANY).code == "too_long"


# Each limit, one by one: what fits goes on, and what does not is cut


@pytest.fixture(scope="module")
def small(level: Isolation, anything: ToolSpec, tmp_path_factory: pytest.TempPathFactory) -> Iterator[Trial]:
    limits = CellLimits(
        memory_mb=128,
        processes=20,
        work_mb=8,
        descriptors=64,
        max_args_bytes=3_000,
        max_answer_bytes=1_000,
        program_ms=1_500,
    )
    cell = level.open("run-1", tmp_path_factory.mktemp("run"), limits)
    yield Trial(cell, anything)
    cell.close()


def test_the_limit_of_memory(small: Trial) -> None:
    code = "hoard = [bytearray(b'x' * (1 << 20)) for _ in range({})]; result = 1"
    assert small.result(code.format(60)) == 1
    failure = small.failure(code.format(200))
    assert (failure.code, str(failure)) == ("crashed", "crashed: signal 9")
    assert small.result("result = 2") == 2


def test_the_limit_of_processes(small: Trial) -> None:
    code = """
    import time
    result = 0
    while result < 50 and tried(lambda: os.fork() or time.sleep(60)) == "open":
        result += 1
    """
    assert 10 <= small.result(code, ANY) <= 20 + 12


def test_the_limit_of_disk(small: Trial) -> None:
    write = "tried(lambda: open('{}', 'wb').write(b'x' * ({} << 20)))"
    assert small.tried("open('a', 'wb').write(b'x' * (7 << 20))") == "open"
    assert small.tried("open('a', 'wb').write(b'x' * (9 << 20))") == "EFBIG"
    code = f"result = [{', '.join(write.format(name, 3) for name in 'abc')}]"
    assert small.result(code) == ["open", "open", "ENOSPC"]


def test_the_limit_of_descriptors(small: Trial) -> None:
    code = """
    hoard = []
    while tried(lambda: hoard.append(open("/dev/null"))) == "open":
        pass
    result = [len(hoard), tried(lambda: open("/dev/null"))]
    """
    assert small.result(code) == [60, "EMFILE"]  # the first four are its own


def test_the_limit_of_time(small: Trial) -> None:
    started = time.monotonic()
    assert small.failure("while True: pass", timeout_ms=300).code == "timeout"
    assert small.failure("import time; time.sleep(60)", ANY).code == "timeout"  # another one for programs
    assert 1.8 <= time.monotonic() - started < 20


def test_the_limits_of_what_is_said(small: Trial) -> None:
    assert small.result(f"result = '{'x' * 900}'") == "x" * 900
    assert small.failure("result = 'x' * 1000").code == "too_long"
    assert small.failure("result = 'x' * 10_000_000").code == "too_long"
    assert small.failure(f"result = 1 # {'x' * 3000}").code == "too_long"


# The end of the cell


@pytest.fixture
def cell(level: Isolation, tmp_path: Path) -> Iterator[Cell]:
    cell = level.open("run-1", tmp_path, CellLimits())
    yield cell
    cell.close()


def test_killing_the_cell_ends_the_call_that_was_waiting(cell: Cell, anything: ToolSpec) -> None:
    trial = Trial(cell, anything)
    timer = threading.Timer(1, cell.kill)
    timer.start()
    assert trial.failure(STUBBORN).code == "gone"
    timer.join()
    assert trial.failure("result = 1").code == "gone"


STUBBORN = """
import signal, time
for number in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
    signal.signal(number, signal.SIG_IGN)
while True:
    time.sleep(1)
"""
