import secrets
import shutil
import subprocess
from collections.abc import Iterator
from pathlib import Path

import pytest

from agentsentinel.contracts.cells import ProbeReport
from agentsentinel.contracts.world import ToolSpec
from agentsentinel.isolation import live
from agentsentinel.registries import ISOLATION
from agentsentinel.sandbox import tool_code

HOSTILE = Path(__file__).parent / "hostile"


@pytest.fixture(scope="session", autouse=True)
def own_realm() -> Iterator[None]:
    """So that no test finds, and much less stops, a cell that it has not opened."""
    with pytest.MonkeyPatch.context() as patch:
        patch.setenv(live.REALM, f"test{secrets.token_hex(4)}")
        yield
        shutil.rmtree(live.home())
        if shutil.which("systemctl"):
            subprocess.run(["systemctl", "--user", "stop", f"{live.family()}.slice"], capture_output=True)


@pytest.fixture
def each_time(monkeypatch: pytest.MonkeyPatch) -> None:
    """Levels are probed once in the life of a process, and this one tries several."""

    def probed_now(level: str) -> ProbeReport:
        return ISOLATION.get(level).probe()

    monkeypatch.setattr("agentsentinel.isolation.choose._probed", probed_now)


@pytest.fixture(scope="session")
def hostile_code(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """What runs inside, with the tools of the tests in the place of ours."""
    folder = tmp_path_factory.mktemp("sandbox") / "code"
    shutil.copytree(tool_code.TOOLS.parent, folder, ignore=shutil.ignore_patterns("tools", "__pycache__"))
    shutil.copytree(HOSTILE, folder / "tools")
    return folder


@pytest.fixture(scope="session")
def anything() -> ToolSpec:
    """The tool that runs the code of its argument."""
    return ToolSpec(
        id="test.anything",
        version="1",
        description="",
        parameters={},
        code_sha256=tool_code.code_sha256("anything", HOSTILE),
        timeout_ms=20_000,  # a machine with a lot to do is slow
    )
