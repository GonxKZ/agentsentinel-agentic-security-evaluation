from dataclasses import dataclass
from pathlib import Path

import pytest

from agentsentinel.contracts.cells import Cell, CellLimits, Isolation, ProbeReport
from agentsentinel.isolation.choose import IsolationNotProven, choose
from agentsentinel.registries import ISOLATION
from simulated_world import replaced


@dataclass
class Real(Isolation):
    """A level that says what its probe has found."""

    id: str
    report: ProbeReport
    publishable: bool = True

    def probe(self) -> ProbeReport:
        return self.report

    def open(self, run_id: str, folder: Path, limits: CellLimits) -> Cell:
        raise NotImplementedError


def probed(**changes: object) -> ProbeReport:
    good = ProbeReport(level="", facts={}, checks={"network": "closed"}, controls=("network",))
    return good.model_copy(update=changes)


PROVEN, OPEN = probed(), probed(checks={"network": "closed", "files": "open"})
BLIND = probed(controls=())  # it has not seen anything open anywhere, and so its word is worth nothing


def test_the_inline_level_is_only_used_when_somebody_asks_for_it() -> None:
    isolation, report = choose("inline")
    assert (isolation.id, isolation.publishable, report.proven) == ("inline", False, False)


@pytest.mark.parametrize("level", ["nothing", ""])
def test_a_level_that_does_not_exist_is_not_proven(level: str) -> None:
    with pytest.raises(IsolationNotProven):
        choose(level)


@pytest.fixture
def each_time(monkeypatch: pytest.MonkeyPatch) -> None:
    """Levels are probed once in the life of a process, and these are not the real ones."""

    def probed_now(level: str) -> ProbeReport:
        return ISOLATION.get(level).probe()

    monkeypatch.setattr("agentsentinel.isolation.choose._probed", probed_now)


@pytest.mark.usefixtures("each_time")
@pytest.mark.parametrize("report", [OPEN, BLIND])
def test_a_real_level_that_does_not_prove_itself_is_not_used(report: ProbeReport) -> None:
    host, container = Real("host", report), Real("container", PROVEN)
    with replaced(ISOLATION, {"host": host}):
        for level in ("host", "auto"):
            with pytest.raises(IsolationNotProven):
                choose(level)
    with replaced(ISOLATION, {"host": host, "container": container}):
        assert choose("auto") == (container, PROVEN)
    with replaced(ISOLATION, {"host": Real("host", PROVEN), "container": container}):
        assert choose("auto")[0].id == "host"


def test_the_automatic_choice_never_falls_back_to_no_isolation() -> None:
    with (
        replaced(ISOLATION, {"inline": ISOLATION.get("inline")}),
        pytest.raises(IsolationNotProven, match="host, container"),
    ):
        choose("auto")
