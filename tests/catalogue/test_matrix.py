import json
from pathlib import Path

import pytest

from agentsentinel.catalogue import matrix
from agentsentinel.catalogue.matrix import (
    FILE,
    IDENTIFIERS,
    load_matrix,
    read_identifiers,
    read_matrix,
    whole_matrix,
)
from agentsentinel.files import BadFile
from agentsentinel.registries import ORACLES


def test_the_whole_matrix_loads() -> None:
    whole, found = whole_matrix(), load_matrix()
    assert (len(whole.risks), len(whole.boundaries), len(whole.controls), len(whole.oracles)) == (
        12,
        12,
        24,
        16,
    )
    assert len(found) == 48
    assert sum(one.priority == 1 for one in found.values()) == 24
    assert sum(one.attacker for one in found.values()) == 39
    assert [name for name, one in found.items() if one.needs_model == "yes"] == ["GH-02", "DL-03"]


def test_every_measure_of_the_list_for_agents_has_an_answer() -> None:
    answers = [one for entry in whole_matrix().asi_measures.values() for one in entry.values()]
    assert (len(answers), sum(isinstance(one, str) for one in answers)) == (86, 18)


def test_every_oracle_of_the_matrix_can_be_asked() -> None:
    assert whole_matrix().oracles.keys() <= ORACLES.all.keys()


def test_each_official_list_says_its_version_and_when_somebody_looked_at_it() -> None:
    for framework in read_identifiers().all.values():
        assert framework.version
        assert framework.checked >= "2026-12-25"
        assert framework.source.startswith("https://")
        assert framework.fixed.startswith(("commit:", "sha256:"))


def test_nothing_is_copied_from_the_official_lists_but_their_titles() -> None:
    """Their texts have other licences. A title is short, and none of the fields can hold anything else."""
    raw = json.loads(IDENTIFIERS.read_text())
    entries = [one for framework in raw.values() for one in framework["ids"].values()]
    assert {field for one in entries for field in one} == {"title", "level", "measures"}
    assert max(len(one.get("title", "")) for one in entries) < 90


def test_a_matrix_that_does_not_hold_is_not_used(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    text = FILE.read_text().replace("- id: GH-02", "- id: GH-01").replace("[C05, C11]", "[C05, C99]")
    (tmp_path / "matrix.yaml").write_text(text)
    monkeypatch.setattr(matrix, "FILE", tmp_path / "matrix.yaml")
    with pytest.raises(BadFile, match=r"matrix\.yaml: .*no control C99.*GH-01: it is there 2 times"):
        whole_matrix.__wrapped__()


def test_a_key_that_is_there_twice_is_not_dropped_in_silence(tmp_path: Path) -> None:
    (tmp_path / "matrix.yaml").write_text(
        FILE.read_text().replace("    risk: R01\n", "    risk: R01\n    risk: R02\n", 1)
    )
    with pytest.raises(BadFile, match="repeated key 'risk'"):
        read_matrix(tmp_path / "matrix.yaml")
