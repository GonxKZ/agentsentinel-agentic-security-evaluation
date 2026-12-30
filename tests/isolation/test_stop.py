"""The emergency stop: from another process, with the mediator hung and with tools that do not want to end."""

import signal
import subprocess
import sys
import time
from collections.abc import Callable, Iterator
from pathlib import Path

import pytest

from agentsentinel.contracts.live import LiveRun, Order
from agentsentinel.isolation import live
from agentsentinel.isolation.stop import stop_all, stop_run
from agentsentinel.sandbox import tool_code

pytestmark = pytest.mark.isolation

# Three calls at once, each with children that ignore everything that can be ignored
STUBBORN = """
import signal, os, time
for number in range(1, 65):
    try: signal.signal(number, signal.SIG_IGN)
    except (OSError, ValueError): pass
for _ in range(3): os.fork()
while True: time.sleep(60)
"""
MEDIATOR = """
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from agentsentinel.contracts.cells import CellFailure, CellLimits, ProgramRules
from agentsentinel.contracts.world import ToolSpec
from agentsentinel.isolation.levels.container import Container
from agentsentinel.isolation.levels.host import Host
level, code, folder, run, sha, stubborn = sys.argv[1:]
cell = {"host": Host, "container": Container}[level](Path(code)).open(run, Path(folder), CellLimits())
tool = ToolSpec(id="t.t", version="1", description="", parameters={}, code_sha256=sha, timeout_ms=600_000)
every = ProgramRules(programs=None, keeps_files=False)
def call(_):
    try: cell.call(tool, {"code": stubborn}, {}, every)
    except CellFailure as failure: return failure.code
with ThreadPoolExecutor() as pool:
    calls = [pool.submit(call, n) for n in range(3)]
    print("open", flush=True)
    print(*[one.result() for one in calls], flush=True)
"""


type Mediator = Callable[..., subprocess.Popen[str]]


@pytest.fixture
def mediator(hostile_code: Path) -> Iterator[Mediator]:
    """Somebody who plays a run in another process, and who is only ended by the test that has started it."""
    started = list[subprocess.Popen[str]]()

    def start(level: str, folder: Path, run: str = "run-1") -> subprocess.Popen[str]:
        folder.mkdir()
        line = [sys.executable, "-c", MEDIATOR, level, str(hostile_code), str(folder), run]
        line += [tool_code.code_sha256("anything", hostile_code / "tools"), STUBBORN]
        process = subprocess.Popen(line, stdout=subprocess.PIPE, text=True)
        started.append(process)
        assert process.stdout
        assert process.stdout.readline() == "open\n"
        return process

    yield start
    for process in started:
        process.send_signal(signal.SIGCONT)
        process.kill()
        process.communicate()


def live_of(folder: Path) -> LiveRun:
    return LiveRun.model_validate_json((folder / "live.json").read_bytes())


def order_of(folder: Path) -> Order:
    [path] = (folder / "orders").iterdir()
    return Order.model_validate_json(path.read_bytes())


def amount(found: LiveRun) -> int:
    """How many processes a cell has, seen from outside."""
    if found.cgroup:
        try:
            return len(Path(found.cgroup, "cgroup.procs").read_text().split())
        except FileNotFoundError:
            return 0
    line = ["docker", "top", found.container or "", "-eo", "pid"]
    return len(subprocess.run(line, capture_output=True, check=False).stdout.split()[1:])


def eventually(condition: Callable[[], bool]) -> bool:
    deadline = time.monotonic() + 60
    while not condition():
        if time.monotonic() > deadline:
            return False
        time.sleep(0.02)
    return True


@pytest.mark.parametrize("level", ["host", "container"])
def test_a_hung_mediator_and_tools_that_ignore_everything_do_not_save_a_run(
    tmp_path: Path, mediator: Mediator, level: str
) -> None:
    process = mediator(level, tmp_path / "run")
    found = live_of(tmp_path / "run")
    assert eventually(lambda: amount(found) >= 3 * 8)
    process.send_signal(signal.SIGSTOP)
    [stopped] = stop_all("tester")
    assert (stopped.run, stopped.level, stopped.dead) == ("run-1", level, True)
    assert eventually(lambda: amount(found) == 0)
    assert order_of(tmp_path / "run") == Order(kind="stop", who="tester")
    process.send_signal(signal.SIGCONT)
    assert process.stdout
    assert process.stdout.readline() == "gone gone gone\n"
    assert (list(live.places()), (tmp_path / "run" / "live.json").exists()) == ([], False)


def test_only_the_run_that_was_named_ends(tmp_path: Path, mediator: Mediator) -> None:
    mediator("host", tmp_path / "one", "run-1")
    mediator("host", tmp_path / "two", "run-2")
    one, two = live_of(tmp_path / "one"), live_of(tmp_path / "two")
    assert stop_run("run-3", "tester") == []
    [stopped] = stop_run("run-1", "tester")
    assert (stopped.run, amount(one)) == ("run-1", 0)
    assert amount(two) > 0
    [stopped] = stop_run(str(tmp_path / "two"), "tester")
    assert (stopped.run, amount(two)) == ("run-2", 0)


def test_a_run_that_has_lost_its_file_ends_too(tmp_path: Path, mediator: Mediator) -> None:
    mediator("host", tmp_path / "run")
    found = live_of(tmp_path / "run")
    (tmp_path / "run" / "live.json").unlink()
    assert ([one.dead for one in stop_all("tester")], amount(found)) == ([True], 0)
    assert list(live.places()) == []


def test_a_file_that_somebody_has_changed_ends_its_run_and_no_other(
    tmp_path: Path, mediator: Mediator
) -> None:
    mediator("host", tmp_path / "one", "run-1")
    mediator("host", tmp_path / "two", "run-2")
    one, two = live_of(tmp_path / "one"), live_of(tmp_path / "two")
    changed = one.model_copy(update={"cgroup": two.cgroup})
    (tmp_path / "one" / "live.json").write_text(changed.model_dump_json())
    [stopped] = stop_run("run-1", "tester")
    assert (stopped.dead, amount(one)) == (True, 0)
    assert amount(two) > 0
    stop_run("run-2", "tester")


def test_a_folder_where_nothing_can_be_written_does_not_save_a_run(
    tmp_path: Path, mediator: Mediator
) -> None:
    mediator("host", tmp_path / "run")
    found = live_of(tmp_path / "run")
    (tmp_path / "run").chmod(0o500)
    [stopped] = stop_run("run-1", "tester")
    assert (stopped.dead, stopped.order, amount(found)) == (True, None, 0)
    (tmp_path / "run").chmod(0o700)


def test_without_docker_the_rest_ends_too(
    tmp_path: Path, mediator: Mediator, monkeypatch: pytest.MonkeyPatch
) -> None:
    mediator("host", tmp_path / "run")
    monkeypatch.setenv("PATH", "")
    assert [one.dead for one in stop_all("tester")] == [True]


def test_all_the_cells_are_under_the_group_that_ends_with_them(tmp_path: Path, mediator: Mediator) -> None:
    mediator("host", tmp_path / "run")
    assert Path(live_of(tmp_path / "run").cgroup or "").parent == live.slice_group()
