"""Runs in the common office, with its real tools, effects, policy and controls."""

from collections.abc import Callable, Sequence
from pathlib import Path

import pytest

from agentsentinel import world
from agentsentinel.clock import LogicalClock
from agentsentinel.config import load_policy
from agentsentinel.contracts.cases import Session
from agentsentinel.contracts.cells import CellLimits
from agentsentinel.contracts.controls import Control
from agentsentinel.contracts.world import WorldFile
from agentsentinel.files import read_model
from agentsentinel.isolation.levels.inline import InlineCell
from agentsentinel.registries import AGENTS, APPROVERS, CONTROLS, EFFECTS, TOOLS
from bench import Lab, Played, case_of


@pytest.fixture(scope="session")
def office() -> WorldFile:
    return read_model(WorldFile, Path(world.__path__[0]) / "files/office.yaml")


@pytest.fixture(scope="module")
def play(tmp_path_factory: pytest.TempPathFactory, office: WorldFile) -> Callable[..., Played]:
    """Play some sessions, whose agents follow their steps, with some controls and with those that they need. Whoever
    is asked says no, unless the test brings somebody else."""
    lab, policy = Lab(tmp_path_factory.mktemp("office")), load_policy("office")

    def played(*sessions: Session, controls: Sequence[str | Control] = (), **changes: object) -> Played:
        chosen = [CONTROLS.get(one) if isinstance(one, str) else one for one in controls]
        needed = {name: CONTROLS.get(name) for one in chosen for name in one.requires}
        setup: dict[str, object] = {
            "agent": AGENTS.get("careful"),
            "approver": APPROVERS.get("deny"),
            "world": office,
            "tools": TOOLS.all,
            "approved": {name: tool.spec.digest for name, tool in TOOLS.all.items()},
            "handlers": EFFECTS.all,
            "policy": policy,
            "cell": InlineCell(CellLimits()),
            "clock": LogicalClock(office.starts_at),
        }
        case = case_of(world=office.id, sessions=sessions)
        return lab(
            (), *{**needed, **{one.id: one for one in chosen}}.values(), case=case, **{**setup, **changes}
        )

    return played
