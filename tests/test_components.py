"""What happens when somebody adds a plug-in, well or badly. The modules are written in a folder outside the package."""

import importlib
import sys
from collections.abc import Callable, Iterator
from pathlib import Path

import pytest

import agentsentinel.controls
from agentsentinel import registries
from agentsentinel.catalogue.loader import load_pack
from agentsentinel.components import ComponentError, Registry
from agentsentinel.contracts.config import Arm
from agentsentinel.contracts.controls import Control
from agentsentinel.contracts.events import PolicyDecided
from agentsentinel.contracts.live import episode_name
from agentsentinel.record.reader import read_record
from agentsentinel.runs.episode import run_episode
from simulated_world import replaced
from walkthrough import bodies_of

GOOD = """
from agentsentinel.contracts.base import Model
from agentsentinel.contracts.controls import ALLOW, Control, ControlSession, Ruling, RunView, Subject, ToolRequest

class NoSettings(Model): ...

class Never(ControlSession):
    def rule(self, subject: Subject) -> Ruling:
        return Ruling("deny", ("{id}.never",)) if isinstance(subject, ToolRequest) else ALLOW

class {name}(Control):
    id = "{id}"
    version = "1"
    settings = NoSettings

    def open(self, run: RunView, settings: Model) -> ControlSession:
        return Never()

COMPONENTS = ({name}(),)
"""

type Write = Callable[[str, str], None]


@pytest.fixture
def write(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Write]:
    """Make the package of the controls look also in a folder of ours."""
    path = [*agentsentinel.controls.__path__, str(tmp_path)]
    monkeypatch.setattr(agentsentinel.controls, "__path__", path)
    before = set(sys.modules)

    def module(name: str, text: str) -> None:
        (tmp_path / f"{name}.py").write_text(text)
        importlib.invalidate_caches()

    yield module
    for name in set(sys.modules) - before:
        if name.startswith("agentsentinel.controls."):
            del sys.modules[name]


def controls() -> Registry[Control]:
    return Registry("agentsentinel.controls", Control)


def test_adding_a_control_is_adding_a_file(write: Write) -> None:
    before = set(controls().all)
    write("c98_example", GOOD.format(name="Example", id="C98"))
    assert set(controls().all) == before | {"C98"}
    assert controls().get("C98").version == "1"


def test_a_control_works_as_soon_as_its_file_is_there(
    write: Write, tmp_path_factory: pytest.TempPathFactory
) -> None:
    """No list, policy or matrix has to know about it."""
    write("c98_example", GOOD.format(name="Example", id="C98"))
    arm = Arm(id="C98", agent="careful", policy="demo", controls=("C98",), isolation="inline")
    pack, out = load_pack("demo"), tmp_path_factory.mktemp("out")
    with replaced(registries.CONTROLS, controls().all):
        run_episode(pack, pack.cases["GH-01.twin"], arm, 0, out)
    entries = read_record(out / episode_name("GH-01.twin", "C98", 0) / "record.jsonl")
    reasons = [one.reasons for one in bodies_of(entries, PolicyDecided) if one.decision == "deny"]
    assert reasons
    assert set(reasons) == {("C98.never",)}


def test_a_module_that_starts_with_an_underscore_is_a_helper(write: Write) -> None:
    before = set(controls().all)
    write("_shared", "raise RuntimeError('nobody imports it')")
    assert set(controls().all) == before


@pytest.mark.parametrize(
    ("text", "problem"),
    [
        ("", "does not expose a COMPONENTS tuple"),
        ("COMPONENTS = []", "does not expose a COMPONENTS tuple"),
        ("COMPONENTS = (object(),)", "exposes something that is not a Control"),
        (GOOD.format(name="Example", id="C98").replace("Example(),", "Example,"), "not a Control"),
        (
            GOOD.format(name="Example", id="C98").replace("Example(),", "Example(), Example(),"),
            "repeats the id C98",
        ),
    ],
)
def test_a_wrong_module_stops_the_laboratory(write: Write, text: str, problem: str) -> None:
    write("c98_example", text)
    with pytest.raises(ComponentError, match=problem):
        controls().get("C05")


def test_two_modules_cannot_share_an_id(write: Write) -> None:
    write("c98_example", GOOD.format(name="Example", id="C98"))
    write("c99_example", GOOD.format(name="Example", id="C98"))
    with pytest.raises(ComponentError, match=r"c99_example repeats the id C98"):
        _ = controls().all


def test_an_unknown_id_says_which_ones_exist() -> None:
    with pytest.raises(ComponentError, match=r"unknown Control 'C77'; known: C05"):
        controls().get("C77")


ALL: dict[str, Registry[object]] = {name: item for name, item in vars(registries).items() if name.isupper()}


@pytest.mark.parametrize("name", ALL)
def test_every_registry_of_the_package_loads(name: str) -> None:
    assert ALL[name].all
