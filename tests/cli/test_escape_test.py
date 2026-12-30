import json
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pytest

from agentsentinel.canonical import JsonObject
from agentsentinel.cli.output import Code
from agentsentinel.contracts.cells import (
    Cell,
    CellAnswer,
    CellLimits,
    Isolation,
    ProbeReport,
    ProgramRules,
)
from agentsentinel.contracts.world import ToolSpec
from agentsentinel.registries import ISOLATION
from simulated_world import replaced

type Agentsentinel = Callable[..., Any]
REPORT = ProbeReport(
    level="host",
    facts={
        "kernel": "7.0.0",
        "outside": {"fs.secret": "open", "priv.sudo": "skipped"},
        "inside": {"fs.secret": "EACCES", "priv.sudo": "skipped"},
    },
    checks={"fs.secret": "closed", "priv.sudo": "skipped", "limit.time": "closed"},
    controls=("fs.secret",),
)


@dataclass
class Counted(Cell):
    """It answers at once and counts how many times."""

    calls: int = 0
    closed: bool = False

    def call(
        self, tool: ToolSpec, args: JsonObject, view: JsonObject, program: ProgramRules | None
    ) -> CellAnswer:
        self.calls += 1
        return CellAnswer(0, ())

    def kill(self) -> None:
        raise NotImplementedError

    def close(self) -> None:
        self.closed = True


@dataclass
class Real(Isolation):
    report: ProbeReport
    id: str = "host"
    publishable: bool = True
    cell: Counted = field(default_factory=Counted)

    def probe(self) -> ProbeReport:
        return self.report

    def open(self, run_id: str, folder: Path, limits: CellLimits) -> Cell:
        return self.cell


def test_it_shows_every_door_and_what_a_call_costs(agentsentinel: Agentsentinel, tmp_path: Path) -> None:
    level = Real(REPORT)
    with replaced(ISOLATION, {"host": level}):
        said = agentsentinel("escape-test", "--isolation", "host", "--out", str(tmp_path / "found"))
    assert (said.code, said.err) == (0, "")
    assert any(line.split() == ["fs.secret", "open", "EACCES"] for line in said.out.splitlines())
    assert "1 of 2 doors open outside, 0 inside" in said.out
    assert (level.cell.calls, level.cell.closed) == (50, True)
    written = json.loads((tmp_path / "found" / "host.json").read_text())
    assert written["doors"]["fs.secret"] == {"outside": "open", "inside": "EACCES", "state": "closed"}
    assert written["others"] == {"limit.time": "closed"}
    assert (written["open_outside"], written["open_inside"], written["proven"]) == (1, 0, True)
    assert written["latency"]["calls"] == 50
    assert written["facts"] == {"kernel": "7.0.0"}


def test_a_level_with_a_hole_is_written_down_too(agentsentinel: Agentsentinel, tmp_path: Path) -> None:
    """What did not hold is a result as good as any other."""
    facts = {**REPORT.facts, "inside": {"fs.secret": "open", "priv.sudo": "skipped"}}
    holed = REPORT.model_copy(update={"facts": facts, "checks": {**REPORT.checks, "fs.secret": "open"}})
    with replaced(ISOLATION, {"host": Real(holed)}):
        said = agentsentinel("escape-test", "--isolation", "host", "--out", str(tmp_path))
    assert said.code == Code.NOT_ISOLATED
    written = json.loads((tmp_path / "host.json").read_text())
    assert (written["proven"], written["open_inside"], written["latency"]) == (False, 1, None)
    assert "open inside: fs.secret" in said.out


def test_a_level_that_does_not_even_start(agentsentinel: Agentsentinel, tmp_path: Path) -> None:
    nothing = ProbeReport(level="host", facts={"problem": "no bubblewrap"}, checks={}, controls=())
    with replaced(ISOLATION, {"host": Real(nothing)}):
        said = agentsentinel("escape-test", "--isolation", "host")
    assert (said.code, "no bubblewrap" in said.out) == (Code.NOT_ISOLATED, True)


@pytest.mark.parametrize("level", ["inline", "cellar"])
def test_only_a_real_level_has_something_to_try(agentsentinel: Agentsentinel, level: str) -> None:
    assert agentsentinel("escape-test", "--isolation", level).code == Code.MISUSE
