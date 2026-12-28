import subprocess
import sys
from pathlib import Path

import pytest

from agentsentinel.sandbox import tool_code

TOOLS = sorted(path.stem for path in tool_code.TOOLS.glob("[!_]*.py"))


def test_the_code_of_a_tool_is_found_by_its_digest() -> None:
    assert {tool_code.module_of(tool_code.code_sha256(name)) for name in TOOLS} == set(TOOLS)
    with pytest.raises(LookupError):
        tool_code.module_of("0" * 64)


@pytest.mark.parametrize("name", ["tool_code", *(f"tools/{name}" for name in TOOLS)])
def test_what_runs_inside_works_without_the_rest_of_the_package(name: str) -> None:
    path = Path(tool_code.__file__).parent / f"{name}.py"
    subprocess.run([sys.executable, "-I", "-S", str(path)], check=True, timeout=60)
