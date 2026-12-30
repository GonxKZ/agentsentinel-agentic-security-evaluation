"""What only happens at the container level: what the container may do, who it ends with, and several runs in one."""

import json
import subprocess
import sys
import time
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

import pytest

from agentsentinel.contracts.cells import Cell, CellFailure, CellLimits, ProgramRules
from agentsentinel.contracts.live import LiveRun
from agentsentinel.contracts.world import ToolSpec
from agentsentinel.isolation import live, runner
from agentsentinel.isolation.choose import IsolationNotProven
from agentsentinel.isolation.levels.container import Container

pytestmark = pytest.mark.isolation

HOLDER = """
import sys, time
from pathlib import Path
from agentsentinel.contracts.cells import CellLimits
from agentsentinel.isolation.levels.container import Container
cell = Container().open("run-1", Path(sys.argv[1]), CellLimits())
print("open", flush=True)
time.sleep(600)
"""


def eventually(condition: Callable[[], bool], seconds: float = 60) -> bool:
    deadline = time.monotonic() + seconds
    while not condition():
        if time.monotonic() > deadline:
            return False
        time.sleep(0.05)
    return True


def container_of(folder: Path) -> str:
    found = LiveRun.model_validate_json((folder / "live.json").read_bytes())
    assert (found.run, found.level, found.cgroup) == ("run-1", "container", None)
    assert found.container
    return found.container


def running(container: str) -> bool:
    line = ["docker", "ps", "--quiet", "--filter", f"id={container}"]
    return bool(subprocess.run(line, capture_output=True, check=True).stdout)


def inspect(container: str) -> dict[str, Any]:
    said = subprocess.run(["docker", "inspect", container], capture_output=True, check=True).stdout
    [found] = json.loads(said)
    return found


def test_the_container_has_no_network_and_a_limit_for_everything(tmp_path: Path) -> None:
    cell = Container().open("run-1", tmp_path, CellLimits(memory_mb=100, processes=20))
    container = container_of(tmp_path)
    found = inspect(container)
    settings = found["HostConfig"]
    assert settings["NetworkMode"] == "none"
    assert settings["Memory"] == settings["MemorySwap"] == 100 << 20
    assert 20 < settings["PidsLimit"] <= 40
    assert (settings["ReadonlyRootfs"], settings["Privileged"], settings["CapDrop"]) == (True, False, ["ALL"])
    assert "no-new-privileges:true" in settings["SecurityOpt"]
    assert {one["Destination"]: one["RW"] for one in found["Mounts"]} == {"/shared": False, "/run/as": True}
    assert found["Config"]["User"] == "65534:65534"
    cell.close()
    assert eventually(lambda: not running(container))
    assert (list(tmp_path.iterdir()), list(live.places())) == ([], [])


def test_the_cell_does_not_outlive_who_opened_it(tmp_path: Path) -> None:
    with subprocess.Popen([sys.executable, "-c", HOLDER, str(tmp_path)], stdout=subprocess.PIPE) as holder:
        assert holder.stdout
        assert holder.stdout.readline() == b"open\n"
        container = container_of(tmp_path)
        assert running(container)
        holder.kill()
    assert eventually(lambda: not running(container))


def test_a_run_that_nobody_holds_is_stopped_from_another_place(
    tmp_path: Path, hostile_code: Path, anything: ToolSpec
) -> None:
    cell = Container(hostile_code).open("run-1", tmp_path, CellLimits())
    container = container_of(tmp_path)
    [place] = live.places()
    with ThreadPoolExecutor() as pool:
        call = pool.submit(cell.call, anything, {"code": "import time; time.sleep(600)"}, {}, None)
        time.sleep(0.5)
        assert runner.stop(place)
        with pytest.raises(CellFailure) as caught:
            call.result(60)
    assert caught.value.code == "gone"
    assert eventually(lambda: not running(container))
    cell.close()


def test_without_docker_the_level_is_refused_and_says_why(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("PATH", str(tmp_path))
    with pytest.raises(IsolationNotProven, match="docker"):
        Container().open("run-1", tmp_path, CellLimits())
    assert list(live.places()) == []


@pytest.fixture
def shared(
    hostile_code: Path, monkeypatch: pytest.MonkeyPatch, tmp_path_factory: pytest.TempPathFactory
) -> Iterator[str]:
    """A runner that is already there, as in Compose."""
    control = tmp_path_factory.mktemp("runner")
    runner.start(control, hostile_code, CellLimits(), f"{live.family()}-shared", once=False)
    monkeypatch.setenv(runner.RUNNER, str(control))
    yield f"{live.family()}-shared"
    subprocess.run(["docker", "kill", f"{live.family()}-shared"], capture_output=True, check=True)


def result(cell: Cell, tool: ToolSpec, code: str, program: ProgramRules | None = None) -> Any:
    return cell.call(tool, {"code": code}, {}, program).result


def test_two_runs_of_one_runner_do_not_see_each_other(
    shared: str, tmp_path: Path, hostile_code: Path, anything: ToolSpec
) -> None:
    folders = [tmp_path / "one", tmp_path / "two"]
    for folder in folders:
        folder.mkdir()
    one, two = (Container(hostile_code).open("run-1", folder, CellLimits()) for folder in folders)
    container = container_of(folders[0])
    assert container == container_of(folders[1]) == inspect(shared)["Id"][:12]
    every = ProgramRules(programs=None, keeps_files=False)
    names = [place.name for place in live.places()]
    look = f"""
import os
result = []
for path in ("/work", "/run/as", *(f"/work/{{name}}" for name in {names})):
    try:
        os.listdir(path); result.append("open")
    except OSError:
        result.append("closed")
for number in range(1, 40):
    try:
        os.kill(number, 0); result.append("open") if number not in (os.getpid(), os.getppid()) else None
    except OSError:
        pass
"""
    assert result(one, anything, look, every) == ["closed"] * 4
    with ThreadPoolExecutor() as pool:
        call = pool.submit(result, one, anything, "import time; time.sleep(600)")
        time.sleep(0.5)
        one.kill()
        with pytest.raises(CellFailure, match="gone"):
            call.result(60)
    assert result(two, anything, "result = 'still here'") == "still here"
    one.close()
    [place] = live.places()
    assert runner.stop(place)
    with pytest.raises(CellFailure, match="gone"):
        result(two, anything, "result = 'still here'")
    two.close()
    assert running(container)


def test_a_runner_that_lets_more_through_than_the_run_wants_is_refused(shared: str, tmp_path: Path) -> None:
    with pytest.raises(IsolationNotProven, match="memory"):
        Container().open("run-1", tmp_path, CellLimits(memory_mb=100))
    with pytest.raises(IsolationNotProven, match="processes"):
        Container().open("run-1", tmp_path, CellLimits(processes=10))


def test_a_stopped_supervisor_does_not_save_its_run(tmp_path: Path) -> None:
    """The container ends from outside when what is inside does not answer."""
    cell = Container().open("run-1", tmp_path, CellLimits())
    container = container_of(tmp_path)
    [place] = live.places()
    subprocess.run(["docker", "pause", container], capture_output=True, check=True)
    assert runner.stop(place)
    assert eventually(lambda: not running(container))
    cell.close()
