"""A pack with several scenarios. All of them are that of the demonstration with another name."""

import shutil
from collections.abc import Callable, Mapping
from itertools import count
from pathlib import Path

import pytest

import agentsentinel.packs


@pytest.fixture
def pack_of(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Callable[..., str]:
    """Write a pack and return its id. A change is a text of the case of a scenario, and the one that replaces it."""
    monkeypatch.setattr(agentsentinel.packs, "__path__", [*agentsentinel.packs.__path__, str(tmp_path)])
    demo, copies = Path(agentsentinel.packs.__path__[0]) / "demo", count()

    def write(
        *scenarios: str, held_out: str = "", changes: Mapping[str, tuple[str, str]] | None = None
    ) -> str:
        folder = tmp_path / f"copy{next(copies)}"
        shutil.copytree(demo, folder)
        text = (folder / "cases" / "GH-01.yaml").read_text()
        (folder / "cases" / "GH-01.yaml").unlink()
        for scenario in scenarios:
            old, new = (changes or {}).get(scenario, ("", ""))
            assert old in text
            (folder / "cases" / f"{scenario}.yaml").write_text(
                text.replace(old, new).replace("GH-01", scenario)
            )
        with (folder / "pack.yaml").open("a") as file:
            file.write(f"held_out: [{held_out}]\n")
        return folder.name

    return write
