import json
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest

from agentsentinel.cli.output import Code
from agentsentinel.contracts.cells import Cell, CellLimits, Isolation, ProbeReport
from agentsentinel.registries import ISOLATION
from simulated_world import replaced

type Agentsentinel = Callable[..., Any]
PROVEN = ProbeReport(level="", facts={}, checks={"files": "closed", "sudo": "skipped"}, controls=("files",))
OPEN = PROVEN.model_copy(update={"checks": {"files": "open"}})
BLIND = ProbeReport(level="", facts={"problem": "no docker"}, checks={}, controls=())


@dataclass
class Real(Isolation):
    """A level that says what its probe has found. The real probe is in tests/isolation."""

    id: str
    report: ProbeReport
    publishable: bool = True

    def probe(self) -> ProbeReport:
        return self.report

    def open(self, run_id: str, folder: Path, limits: CellLimits) -> Cell:
        raise NotImplementedError


def test_it_says_which_levels_hold_and_which_one_is_taken(agentsentinel: Agentsentinel) -> None:
    with replaced(ISOLATION, {"host": Real("host", PROVEN), "container": Real("container", BLIND)}):
        said = agentsentinel("doctor")
    assert (said.code, said.err) == (0, "")
    assert (
        "host: proven\n  1 checks closed inside, and 1 doors open outside. Not tried here: sudo." in said.out
    )
    assert "container: not proven" in said.out
    assert "no docker" in said.out


@pytest.mark.parametrize(
    "report", [OPEN, BLIND], ids=["something answers", "there is nothing to isolate with"]
)
def test_without_a_proven_level_it_ends_with_its_own_code(agentsentinel: Agentsentinel, report: Any) -> None:
    with replaced(ISOLATION, {"host": Real("host", report), "container": Real("container", report)}):
        said = agentsentinel("doctor")
    assert said.code == Code.NOT_ISOLATED
    assert said.out.count("not proven") == 2


def test_only_the_level_that_was_asked_for_is_tried(agentsentinel: Agentsentinel) -> None:
    with replaced(ISOLATION, {"host": Real("host", PROVEN), "container": Real("container", OPEN)}):
        assert agentsentinel("doctor", "--isolation", "container").code == Code.NOT_ISOLATED
        assert agentsentinel("doctor", "--isolation", "host").code == 0


def test_no_isolation_is_never_proven(agentsentinel: Agentsentinel) -> None:
    assert agentsentinel("doctor", "--isolation", "inline").code == Code.NOT_ISOLATED


def test_a_level_that_does_not_exist_is_a_mistake_of_whoever_writes(agentsentinel: Agentsentinel) -> None:
    said = agentsentinel("doctor", "--isolation", "cellar")
    assert (said.code, said.out) == (Code.MISUSE, "")
    assert "cellar" in said.err


def test_a_program_reads_one_object_per_level(agentsentinel: Agentsentinel) -> None:
    with replaced(ISOLATION, {"host": Real("host", PROVEN), "container": Real("container", OPEN)}):
        said = agentsentinel("doctor", "--json")
    host, container = (json.loads(line) for line in said.out.splitlines())
    assert (host["level"], host["proven"], host["problem"]) == ("host", True, None)
    assert (container["proven"], container["problem"]) == (False, "open inside: files")
    assert container["checks"] == OPEN.checks


def test_what_another_program_says_does_not_give_orders_to_the_terminal(agentsentinel: Agentsentinel) -> None:
    report = BLIND.model_copy(update={"facts": {"problem": "\x1b[2Jgone"}})
    with replaced(ISOLATION, {"host": Real("host", report)}):
        assert "\x1b" not in agentsentinel("doctor", "--isolation", "host").out
