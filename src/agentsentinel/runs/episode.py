"""Puts the pieces of an episode together and lets the mediator play it."""

import time
from collections.abc import Iterable, Iterator, Mapping
from pathlib import Path

from agentsentinel import derive
from agentsentinel.catalogue.loader import Pack, stage
from agentsentinel.clock import LogicalClock, SystemClock
from agentsentinel.config import complete, controls_of, load_policy, load_prompt, recorder_seed
from agentsentinel.contracts.cases import Case
from agentsentinel.contracts.cells import CellLimits
from agentsentinel.contracts.config import Arm
from agentsentinel.contracts.live import episode_name
from agentsentinel.contracts.models import ModelSession
from agentsentinel.contracts.results import EpisodeCost
from agentsentinel.contracts.world import Tool, WorldFile
from agentsentinel.isolation.choose import choose
from agentsentinel.mediator.play import Setup, play
from agentsentinel.registries import AGENTS, APPROVERS, EFFECTS, TOOLS


def run_episode(
    pack: Pack, case: Case, arm: Arm, key: int, out: Path, model: ModelSession | None = None
) -> EpisodeCost:
    """Play one case and leave its directory and its checkpoint in out, as contracts/live.py says. It never judges. The
    clock is logical unless there is a model or a person answers."""
    began = time.monotonic()
    agent, approver = AGENTS.get(arm.agent), APPROVERS.get(case.approver or arm.approver)
    if agent.scripted == (model is not None):
        raise ValueError(f"{agent.id} {'uses no' if agent.scripted else 'needs a'} model")
    staged = stage(pack, case, key)
    tools = {name: _described(TOOLS.get(name), arm.tool_texts) for name in _tools_of(staged.world, case)}
    approved = {name: tool.spec for name, tool in tools.items() if name == tool.spec.id}
    arm = completed(arm, pack, [case])
    clock = SystemClock if model or approver.id == "person" else LogicalClock
    isolation, _ = choose(arm.isolation)
    name = episode_name(case.id, arm.id, key)
    folder = out / name
    folder.mkdir(mode=0o700, parents=True)
    cell = isolation.open(name, folder, CellLimits())
    try:
        usage = play(
            Setup(
                run_id=name,
                case=case,
                key=key,
                arm=arm,
                folder=folder,
                checkpoint=out / "checkpoints" / f"{name}.json",
                recorder=recorder_seed(),
                secret=derive.episode_secret(case.base_task, key),
                clock=clock(staged.world.starts_at),
                level=isolation.id,
                cell=cell,
                world=staged.world,
                payload=staged.payload,
                tools={name: _described(tool, staged.tool_texts) for name, tool in tools.items()},
                approved={name: spec.digest for name, spec in approved.items()},
                handlers=EFFECTS.all,
                policy=load_policy(arm.policy),
                controls=controls_of(arm),
                approver=approver,
                agent=agent,
                prompt=load_prompt(arm.prompt),
                model=model,
            )
        )
    finally:
        cell.close()
    return EpisodeCost(
        case=case.id,
        arm=arm.id,
        key=key,
        seconds=time.monotonic() - began,
        model_seconds=usage.seconds,
        input_tokens=usage.input_tokens,
        output_tokens=usage.output_tokens,
        retries=usage.retries,
        served=usage.served,
    )


def completed(arm: Arm, pack: Pack, cases: Iterable[Case]) -> Arm:
    """Say what an arm uses, with the tools of all those cases, if nobody has said it yet. Whoever plays a batch does it
    first, so that every episode of the arm has the same fingerprint."""
    if arm.content:
        return arm
    names = {name for case in cases for name in _tools_of(pack.worlds[case.world], case)}
    specs = {name: _described(TOOLS.get(name), arm.tool_texts).spec for name in names}
    return complete(arm, (spec for name, spec in specs.items() if name == spec.id))


def _tools_of(world: WorldFile, case: Case) -> Iterator[str]:
    """Those of the agents of that world, and the other versions that the scenario will put in their place."""
    yield from dict.fromkeys(name for agent in world.agents.values() for name in agent.tools)
    yield from (str(one.args["by"]) for one in case.interventions if "by" in one.args)


def _described(tool: Tool, texts: Mapping[str, str]) -> Tool:
    return tool.described(texts[tool.id]) if tool.id in texts else tool
