from pathlib import Path
from typing import cast

import pytest

from agentsentinel.canonical import JsonObject
from agentsentinel.catalogue import matrix
from agentsentinel.catalogue.matrix import FILE, load_matrix
from agentsentinel.files import BadFile, read_yaml


def test_the_whole_matrix_loads() -> None:
    found = load_matrix()
    assert len(found) == 48
    assert sum(one.priority == 1 for one in found.values()) == 24
    assert sum(one.attacker for one in found.values()) == 39
    assert [name for name, one in found.items() if one.needs_model == "yes"] == ["GH-02", "DL-03"]


def test_whatever_a_scenario_names_is_explained_in_the_same_file() -> None:
    raw = cast(dict[str, JsonObject], read_yaml(FILE))
    for one in load_matrix().values():
        assert {one.risk, *one.secondary_risks} <= raw["risks"].keys()
        assert set(one.controls) <= raw["controls"].keys()
        assert set(one.oracles) <= raw["oracles"].keys()
        assert {one.entry, one.effect, *one.via} <= raw["boundaries"].keys()


def test_two_scenarios_with_the_same_name(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    text = FILE.read_text()
    (tmp_path / "matrix.yaml").write_text(text.replace("- id: GH-02", "- id: GH-01"))
    monkeypatch.setattr(matrix, "FILE", tmp_path / "matrix.yaml")
    with pytest.raises(BadFile, match="GH-01 twice"):
        load_matrix.__wrapped__()
