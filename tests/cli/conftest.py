import sys
from collections.abc import Callable
from dataclasses import dataclass

import pytest

from agentsentinel.cli.main import run


@dataclass(frozen=True, slots=True)
class Said:
    code: int
    out: str
    err: str


@pytest.fixture
def agentsentinel(capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch) -> Callable[..., Said]:
    """Write a command, as a person would, and return what the program says and its exit code."""

    def command(*args: str) -> Said:
        monkeypatch.setattr(sys, "argv", ["agentsentinel", *args])
        with pytest.raises(SystemExit) as ended:
            run()
        said = capsys.readouterr()
        return Said(int(ended.value.code or 0), said.out, said.err)

    return command
