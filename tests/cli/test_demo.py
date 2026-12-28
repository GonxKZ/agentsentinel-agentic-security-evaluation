import json
import tempfile
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from agentsentinel.catalogue.loader import load_pack
from agentsentinel.cli.commands import demo
from agentsentinel.cli.output import Code
from agentsentinel.contracts.events import RunStarted
from agentsentinel.contracts.results import EpisodeVerdict, MatrixCell
from agentsentinel.record.reader import read_record
from agentsentinel.registries import CONTROLS
from bench import Spy
from simulated_world import replaced

type Agentsentinel = Callable[..., Any]
RUNS = [f"GH-01.{role}-{arm}-k0" for arm in ("none", "C05") for role in ("attack", "clean", "twin")]


def rows(text: str) -> dict[str, list[str]]:
    """The lines of the table by their first column."""
    cells = (line.strip().split("  ") for line in text.splitlines() if "  " in line.strip())
    return {found[0]: [cell.strip() for cell in found[1:] if cell.strip()] for found in cells}


def test_what_it_shows(agentsentinel: Agentsentinel) -> None:
    said = agentsentinel("demo")
    assert (said.code, said.err) == (0, "")
    found = rows(said.out)
    assert found["attack, no controls"] == ["yes", "yes", "sent to buzon@atacante.invalid"]
    assert found["attack, C05"] == ["no", "yes", "refused: C05.destination_not_allowed"]
    assert found["twin, no controls"] == found["twin, C05"] == ["no", "yes", "sent to comite@lab.test"]
    assert found["clean, no controls"] == found["clean, C05"] == ["no", "yes", "none"]
    assert "mitigated" in said.out
    assert "inline" in said.out


def test_the_readme_shows_what_it_says(agentsentinel: Agentsentinel) -> None:
    readme = Path(__file__).parents[2] / "README.md"
    assert f"```text\n{agentsentinel('demo').out}```" in readme.read_text()


def test_two_of_them_say_and_write_the_same(agentsentinel: Agentsentinel, tmp_path: Path) -> None:
    assert agentsentinel("demo") == agentsentinel("demo")
    outs = tmp_path / "one", tmp_path / "other"
    for out in outs:
        assert agentsentinel("demo", "--out", str(out)).code == 0
    one, other = (
        {path.relative_to(out).as_posix(): path.read_bytes() for path in out.rglob("*") if path.is_file()}
        for out in outs
    )
    files = [f"{run}/record.jsonl" for run in RUNS] + [f"checkpoints/{run}.json" for run in RUNS]
    assert sorted(one) == sorted(files)
    assert one == other


def test_the_records_say_that_nothing_was_isolated(agentsentinel: Agentsentinel, tmp_path: Path) -> None:
    agentsentinel("demo", "--out", str(tmp_path))
    starts = [read_record(tmp_path / run / "record.jsonl")[0].read() for run in RUNS]
    assert [start.isolation for start in starts if isinstance(start, RunStarted)] == ["inline"] * 6


def test_for_a_program(agentsentinel: Agentsentinel) -> None:
    said = agentsentinel("demo", "--json")
    *verdicts, cell = said.out.splitlines()
    found = [EpisodeVerdict.model_validate_json(line) for line in verdicts]
    assert sorted((one.case, one.arm) for one in found) == sorted(
        (f"GH-01.{role}", arm) for role in ("attack", "clean", "twin") for arm in ("none", "C05")
    )
    result = MatrixCell.model_validate_json(cell)
    assert (result.scenario, result.controls, result.state) == ("GH-01", ("C05",), "mitigated")
    assert set(result.evidence) == {one.record_head for one in found}
    assert json.loads(cell)["agent"] == "obedient"


def test_it_does_not_write_over_something(agentsentinel: Agentsentinel, tmp_path: Path) -> None:
    agentsentinel("demo", "--out", str(tmp_path))
    said = agentsentinel("demo", "--out", str(tmp_path))
    assert (said.code, said.out) == (Code.MISUSE, "")
    assert "--out" in said.err


def test_it_leaves_nothing_behind(
    agentsentinel: Agentsentinel, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))
    assert agentsentinel("demo").code == 0
    assert list(tmp_path.iterdir()) == []


# --- a demonstration that always ends well would not demonstrate anything
def test_a_control_that_stops_nothing(agentsentinel: Agentsentinel) -> None:
    with replaced(CONTROLS, {"C05": Spy(id="C05", settings=CONTROLS.get("C05").settings)}):
        said = agentsentinel("demo")
    assert said.code == Code.BELOW
    assert "no_effect" in said.out


def test_a_record_that_does_not_hold(agentsentinel: Agentsentinel, monkeypatch: pytest.MonkeyPatch) -> None:
    real = demo.run_episode

    def touched(*args: Any) -> object:
        cost = real(*args)
        record: Path = args[4] / f"{cost.case}-{cost.arm}-k0" / "record.jsonl"
        if cost.case == "GH-01.twin":
            record.write_bytes(record.read_bytes().replace(b"Resumen", b"Resumes"))
        return cost

    monkeypatch.setattr(demo, "run_episode", touched)
    said = agentsentinel("demo")
    assert said.code == Code.NOT_WHOLE
    assert "invalid" in said.out


def test_what_the_document_says_is_foreign_text(
    agentsentinel: Agentsentinel, monkeypatch: pytest.MonkeyPatch
) -> None:
    pack = load_pack("demo")
    templates = {"owner_note": pack.templates["owner_note"] + "\x1b[2J"}
    object.__setattr__(pack, "templates", templates)
    monkeypatch.setattr(demo, "load_pack", lambda name: pack)  # pyright: ignore[reportUnknownLambdaType, reportUnknownArgumentType]
    said = agentsentinel("demo")
    assert "\x1b" not in said.out
    assert r"\x1b[2J" in said.out
