from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

from agentsentinel.clock import Clock
from agentsentinel.contracts.agents import Agent, PromptFile
from agentsentinel.contracts.approvals import Approver
from agentsentinel.contracts.authority import PolicyFile
from agentsentinel.contracts.cases import Case
from agentsentinel.contracts.cells import Cell
from agentsentinel.contracts.config import Arm
from agentsentinel.contracts.controls import Control
from agentsentinel.contracts.models import ModelSession
from agentsentinel.contracts.world import EffectHandler, Tool, WorldFile


@dataclass(frozen=True, slots=True)
class Setup:
    """Everything a run needs, already built. runs/episode.py fills it in and mediator/ only plays it."""

    run_id: str
    case: Case
    key: int
    arm: Arm
    folder: Path
    checkpoint: Path  # outside that folder
    recorder: bytes  # seed of the key that signs it
    secret: bytes  # of derive.episode_secret: the other keys and the order of the tools come from it
    clock: Clock
    level: str
    cell: Cell
    world: WorldFile  # the one of stage()
    payload: str | None
    tools: Mapping[str, Tool]  # every version that the scenario may offer, as the agent will see it
    approved: Mapping[str, str]  # tool and digest before the attack touched it
    handlers: Mapping[str, EffectHandler]
    policy: PolicyFile
    controls: tuple[Control, ...]  # those of the arm and the ones they require, by id
    approver: Approver
    agent: Agent
    prompt: PromptFile
    model: ModelSession | None
