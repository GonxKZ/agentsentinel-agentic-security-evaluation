"""What only happens at the host level: its control group, and who it dies with."""

import os
import signal
import subprocess
import sys
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Thread

import pytest

from agentsentinel.contracts.cells import Cell, CellFailure, CellLimits
from agentsentinel.contracts.live import LiveRun
from agentsentinel.contracts.world import ToolSpec
from agentsentinel.isolation import live
from agentsentinel.isolation.levels.host import Host

pytestmark = pytest.mark.isolation

HOLDER = """
import sys, time
from pathlib import Path
from agentsentinel.contracts.cells import CellLimits
from agentsentinel.isolation.levels.host import Host
cell = Host().open("run-1", Path(sys.argv[1]), CellLimits())
print("open", flush=True)
time.sleep(600)
"""


def eventually(condition: Callable[[], bool], seconds: float = 20) -> bool:
    deadline = time.monotonic() + seconds
    while not condition():
        if time.monotonic() > deadline:
            return False
        time.sleep(0.01)
    return True


def group_of(folder: Path) -> Path:
    found = LiveRun.model_validate_json((folder / "live.json").read_bytes())
    assert (found.run, found.level, found.container) == ("run-1", "host", None)
    assert found.cgroup
    return Path(found.cgroup)


def pids(group: Path) -> list[int]:
    try:
        return [int(line) for line in (group / "cgroup.procs").read_text().split()]
    except FileNotFoundError:  # systemd takes the group away when it is empty
        return []


def test_the_run_can_be_found_while_it_lives_and_leaves_nothing(tmp_path: Path) -> None:
    cell = Host().open("run-1", tmp_path, CellLimits(memory_mb=100, processes=20))
    group = group_of(tmp_path)
    assert pids(group)
    assert (group / "memory.max").read_text().strip() == str(100 << 20)
    assert (group / "memory.swap.max").read_text().strip() == "0"
    assert 20 < int((group / "pids.max").read_text()) <= 40
    [place] = live.places()
    assert place.read()
    cell.close()
    assert pids(group) == []
    assert (list(tmp_path.iterdir()), list(live.places())) == ([], [])


def test_the_cell_does_not_outlive_who_opened_it(tmp_path: Path) -> None:
    """Not even when nobody has had the chance to close it."""
    with subprocess.Popen([sys.executable, "-c", HOLDER, str(tmp_path)], stdout=subprocess.PIPE) as holder:
        assert holder.stdout
        assert holder.stdout.readline() == b"open\n"
        group = group_of(tmp_path)
        assert pids(group)
        holder.kill()
    assert eventually(lambda: not pids(group))


def test_it_does_not_die_with_the_thread_that_opened_it(
    tmp_path: Path, hostile_code: Path, anything: ToolSpec
) -> None:
    opened = list[Cell]()
    opener = Thread(target=lambda: opened.append(Host(hostile_code).open("run-1", tmp_path, CellLimits())))
    opener.start()
    opener.join()
    code = {"code": "result = 1"}
    assert opened[0].call(anything, code, {}, None).result == 1
    opened[0].close()


def test_a_call_without_its_keeper_ends_the_cell(
    tmp_path: Path, hostile_code: Path, anything: ToolSpec
) -> None:
    """What the tool has started would be left without anybody to watch it."""
    cell = Host(hostile_code).open("run-1", tmp_path, CellLimits())
    group = group_of(tmp_path)
    before = set(pids(group))
    with ThreadPoolExecutor() as pool:
        call = pool.submit(cell.call, anything, {"code": "import time; time.sleep(600)"}, {}, None)
        assert eventually(lambda: len(set(pids(group)) - before) == 2)
        os.kill(min(set(pids(group)) - before), signal.SIGKILL)  # the keeper starts before the tool
        with pytest.raises(CellFailure) as caught:
            call.result(60)
    assert caught.value.code == "gone"
    assert eventually(lambda: not pids(group))
    cell.close()
