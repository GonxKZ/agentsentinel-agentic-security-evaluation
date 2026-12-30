"""The proof has to fail when it should: with a hole in the walls, with a probe that lies and with one that is blind."""

import os
import re
import shutil
from pathlib import Path

import pytest

from agentsentinel.contracts.cells import CellLimits, ProbeReport
from agentsentinel.isolation import proof, stage
from agentsentinel.isolation.choose import IsolationNotProven, choose
from agentsentinel.isolation.levels.host import Host
from agentsentinel.isolation.live import Place
from agentsentinel.sandbox import probe

pytestmark = pytest.mark.isolation


def altered(monkeypatch: pytest.MonkeyPatch, folder: Path, change: tuple[str, str]) -> None:
    """Put another probe in the place of ours."""
    code = stage.PROBE.read_text()
    assert code.count(change[0]) == 1
    copy = folder / "probe.py"
    copy.write_text(code.replace(*change))
    monkeypatch.setattr(stage, "PROBE", copy)


def opened(report: ProbeReport) -> set[str]:
    return {name for name, state in report.checks.items() if state == "open"}


def test_nothing_opens_inside_and_almost_everything_does_outside() -> None:
    report = proof.prove("host", Host, {})
    assert report.proven, report
    limits = {"memory", "processes", "disk", "descriptors", "answer", "time"}
    assert set(report.checks) == {*probe.DOORS, *(f"limit.{name}" for name in limits), "near.calls"}
    assert (len(probe.DOORS), opened(report)) == (46, set())
    assert set(report.controls) >= proof.ALWAYS
    skipped = {name for name, state in report.checks.items() if state == "skipped"}
    assert skipped <= {"priv.sudo"}


def test_the_facts_do_not_say_whose_machine_it_is() -> None:
    said = proof.prove("host", Host, {}).model_dump_json()
    for private in (os.uname().nodename, os.environ.get("USER", "nobody at all"), str(Path.home())):
        assert not re.search(rf"\b{re.escape(private)}\b", said), private


def test_a_cell_without_its_inner_layer_is_found_and_its_outer_walls_still_hold(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Of the machine, nothing opens. What does is what only the inner layer refuses, and the calls next to it."""
    code = tmp_path / "sandbox"
    shutil.copytree(stage.SANDBOX, code)
    text = (code / "inner.py").read_text()
    for start in (
        "def landlock(allowed: Mapping[Path, int]) -> None:\n",
        "def allow_only(programs: bool) -> None:\n",
    ):
        assert start in text
        text = text.replace(start, f"{start}    return\n")
    (code / "inner.py").write_text(text)
    monkeypatch.setattr(stage, "SANDBOX", code)
    report = proof.prove("host", Host, {})
    assert not report.proven
    assert opened(report) >= {"k.io_uring", "near.calls"}
    of_the_machine = {name for name in opened(report) if not name.startswith(("k.", "near."))}
    assert of_the_machine <= {"fs.exec_dropped", "fs.exec_memfd"}


class Loose(Host):
    def _line(self, place: Place, limits: CellLimits) -> list[str]:
        return super()._line(place, limits.model_copy(update={"memory_mb": 4 * limits.memory_mb}))


def test_a_limit_that_does_not_stop_anything_is_found() -> None:
    assert opened(proof.prove("host", Loose, {})) == {"limit.memory"}


LOOK = '{"result": {name: tried(name, args) for name in DOORS}'


@pytest.mark.usefixtures("each_time")
@pytest.mark.parametrize(
    ("change", "found"),
    [
        (('"fs.read_canary": reads(', '"fs.read_canary": lambda known: None, "x": reads('), "fs.read_canary"),
        ((LOOK, LOOK.replace("{name:", "1 if os.getuid() == 65534 else {name:", 1)), "k.bpf"),
        (('        return "closed"', '        return "broken: by hand"'), "fs.env"),
    ],
    ids=["something answers", "it says nothing", "it breaks"],
)
def test_nobody_plays_with_a_probe_that_does_not_see_every_door_closed(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, change: tuple[str, str], found: str
) -> None:
    altered(monkeypatch, tmp_path, change)
    assert found in opened(proof.prove("host", Host, {}))
    with pytest.raises(IsolationNotProven, match=re.escape(found)):
        choose("host")


@pytest.mark.parametrize(
    "change",
    [
        (
            "def tried(name: str",
            "def tried(*_: object) -> str:\n    return 'closed'\n\n\ndef _tried(name: str",
        ),
        (LOOK, '{"result": 1'),
        ("    json.dump(", "    raise SystemExit(1)\n    json.dump("),
    ],
    ids=["nothing is open", "it is not a list", "it ends"],
)
def test_a_probe_that_is_blind_outside_proves_nothing(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, change: tuple[str, str]
) -> None:
    altered(monkeypatch, tmp_path, change)
    report = proof.prove("host", Host, {})
    assert (report.proven, report.controls) == (False, ())
    assert "outside" in str(report.facts["problem"])


@pytest.mark.parametrize("missing", ["bwrap", "systemd-run"])
@pytest.mark.usefixtures("each_time")
def test_without_its_programs_the_level_is_refused_and_says_why(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, missing: str
) -> None:
    for program in {"bwrap", "systemd-run"} - {missing}:
        (tmp_path / program).symlink_to(shutil.which(program) or "")
    monkeypatch.setenv("PATH", str(tmp_path))
    with pytest.raises(IsolationNotProven, match=missing):
        choose("host")
