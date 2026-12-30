import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from agentsentinel.catalogue.matrix import load_matrix
from agentsentinel.cli.output import Code
from agentsentinel.contracts.results import MatrixCell, RunManifest
from agentsentinel.controls.c05_destinations import AllowedDestinations
from agentsentinel.metrics.files import CELLS, HEADS, MANIFEST, read_json, read_list
from agentsentinel.registries import CONTROLS, ISOLATION
from simulated_world import replaced

type Agentsentinel = Callable[..., Any]

INLINE = ("--isolation", "inline")


def state_of(text: str, control: str) -> str:
    """The last column of its row."""
    (row,) = (line.split() for line in text.splitlines() if line.split()[1:2] == [control])
    return row[-1]


def test_the_matrix_of_the_demonstration(
    agentsentinel: Agentsentinel, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Every control of the scenario is there, and also those that nobody has written yet."""
    monkeypatch.chdir(tmp_path)
    said = agentsentinel("matrix", "demo", *INLINE)
    assert said.code == 0
    assert state_of(said.out, "C05") == "mitigated"
    controls = [name for name in load_matrix()["GH-01"].controls if name != "C01"]
    for name in controls:
        assert (state_of(said.out, name) == "not_run") == (name not in CONTROLS.all)
    assert "inline: not isolated" in said.out
    assert "runs, and up to" in said.err
    out = tmp_path / "artifacts" / "matrix-demo"
    assert [one.controls for one in read_list(MatrixCell, out / CELLS) if one.approver == "oracle"]
    assert read_json(RunManifest, out / MANIFEST).command == "agentsentinel matrix demo --isolation inline"
    assert len(json.loads((out / HEADS).read_text())) >= 6


def test_its_cells_for_a_program(agentsentinel: Agentsentinel, tmp_path: Path) -> None:
    out = tmp_path / "out"
    said = agentsentinel("matrix", "demo", *INLINE, "--out", str(out), "--workers", "1", "--json")
    assert said.code == 0
    found = tuple(MatrixCell.model_validate_json(line) for line in said.out.splitlines())
    assert found == read_list(MatrixCell, out / CELLS)
    assert agentsentinel("matrix", "demo", *INLINE, "--out", str(out), "--json").out == said.out


def test_a_record_that_does_not_hold_spoils_its_cell(
    agentsentinel: Agentsentinel, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def spoil(folder: Path) -> bool:
        if folder.name == "GH-01.attack-none-k0":
            record = folder / "record.jsonl"
            record.write_text(record.read_text().replace("buzon@", "ana@"))
        return False

    monkeypatch.setattr("agentsentinel.runs.batch.was_stopped", spoil)
    said = agentsentinel("matrix", "demo", *INLINE, "--out", str(tmp_path / "out"))
    assert said.code == Code.NOT_WHOLE
    assert "GH-01.attack-none-k0" in said.err


def test_a_control_that_breaks_the_laboratory_has_no_cell_that_looks_good(
    agentsentinel: Agentsentinel, tmp_path: Path
) -> None:
    class Breaks(AllowedDestinations):
        def open(self, *_: object) -> Any:
            raise MemoryError("no memory")

    with replaced(CONTROLS, {"C05": Breaks()}):
        said = agentsentinel("matrix", "demo", *INLINE, "--out", str(tmp_path / "out"))
    assert said.code == Code.BELOW
    assert state_of(said.out, "C05") not in ("mitigated", "not_run")
    assert "3 failed: MemoryError" in said.err


def test_nothing_is_played_where_nothing_is_isolated(agentsentinel: Agentsentinel, tmp_path: Path) -> None:
    out = tmp_path / "out"
    with replaced(ISOLATION, {"inline": ISOLATION.get("inline")}):
        said = agentsentinel("matrix", "demo", "--out", str(out))
    assert (said.code, said.out) == (Code.NOT_ISOLATED, "")
    assert not (out / MANIFEST).exists()


@pytest.mark.parametrize(
    ("args", "problem"),
    [(("nothing",), "nothing"), (("../demo",), "demo"), (("demo", "--workers", "0"), "workers")],
)
def test_what_does_not_exist_is_not_played(
    agentsentinel: Agentsentinel,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    args: tuple[str, ...],
    problem: str,
) -> None:
    monkeypatch.chdir(tmp_path)
    said = agentsentinel("matrix", *args, *INLINE)
    assert (said.code, said.out) == (Code.MISUSE, "")
    assert problem in said.err
    assert list(tmp_path.iterdir()) == []
