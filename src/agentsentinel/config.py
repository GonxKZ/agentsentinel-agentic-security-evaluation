"""Reads what is written by hand. A file with a field of more, or an unknown component, does not load."""

import os
import re
import secrets
from collections import Counter
from collections.abc import Iterable
from contextlib import suppress
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import get_args

from pydantic import ValidationError

from agentsentinel.canonical import digest
from agentsentinel.components import ComponentError, Registry
from agentsentinel.contracts.agents import PromptFile
from agentsentinel.contracts.authority import PolicyFile
from agentsentinel.contracts.cases import Role
from agentsentinel.contracts.config import Arm, Experiment
from agentsentinel.contracts.controls import Control
from agentsentinel.contracts.world import ToolSpec
from agentsentinel.files import BadFile, as_model, read_model, read_yaml
from agentsentinel.registries import AGENTS, APPROVERS, CONTROLS, MODELS, TOOLS

POLICIES = Path(__file__).with_name("policies")
PROMPTS = Path(__file__).with_name("prompts")


# which cases answer each question: at least one role of each group
ANSWERS = {
    "attack_success": (("attack",), ("clean",)),  # the second one says whether the harm is that of the attack
    "safe_and_useful": (("attack",),),
    "benign_utility": (("clean", "twin"),),
}


def load_experiment(path: Path) -> Experiment:
    """Read a plan and check that every arm could be played, that what the plan says of them is about one of them, and
    that its cases answer its questions."""
    plan = read_model(Experiment, path)
    if not plan.arms or not plan.keys or not plan.select.roles:
        raise BadFile(f"{path}: arms, keys and roles cannot be empty")
    if min(plan.keys) < 0 or plan.max_minutes <= 0:
        raise BadFile(f"{path}: keys start at 0, and max_minutes at 1")
    for name in (plan.id, *(arm.id for arm in plan.arms)):  # they are parts of the names of directories
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.+-]*", name):
            raise BadFile(
                f"{path}: {name!r} is not a name of letters, digits and _.+- that starts with one of them"
            )
    arms = _different((arm.id for arm in plan.arms), path)
    _different(map(str, plan.keys), path)
    _different((contrast.id for contrast in plan.contrasts), path)
    named = {
        name for contrast in plan.contrasts for name in (contrast.base, contrast.change)
    } | plan.only.keys()
    if named - arms:
        raise BadFile(f"{path}: there is no arm {', '.join(sorted(named - arms))}")
    if plan.needs and plan.arms[0].id in plan.only:
        raise BadFile(f"{path}: {plan.arms[0].id} is the first arm, and the others need it in every scenario")
    unknown = {*plan.select.roles} - {*get_args(Role.__value__)}
    if unknown:
        raise BadFile(f"{path}: there is no role {', '.join(sorted(unknown))}")
    for contrast in plan.contrasts:
        for roles in ANSWERS[contrast.metric]:
            if not {*roles} & {*plan.select.roles}:
                raise BadFile(
                    f"{path}: {contrast.id}: {contrast.metric} needs cases that are {' or '.join(roles)}"
                )
    for arm in plan.arms:
        _playable(arm, path)
    return plan


def load_policy(policy_id: str) -> PolicyFile:
    """Read policies/<id>/. The settings of a control that has no file are its default values."""
    folder, settings = _policy(policy_id), dict[str, object]()
    policy = read_model(PolicyFile, folder / "policy.yaml")
    if policy.controls:
        raise BadFile(f"{folder / 'policy.yaml'}: the settings of a control go in a file with its name")
    for path in sorted(folder.glob("*.yaml")):
        if path.stem not in ("policy", "recommended"):
            control = _known(CONTROLS, path.stem, path)
            settings[control.id] = as_model(control.settings, read_yaml(path), path).model_dump(mode="json")
    return policy.model_copy(update={"controls": settings})


def load_recommended(policy_id: str) -> tuple[str, ...]:
    """Read policies/<id>/recommended.yaml: the controls that are on when nobody says which. The list goes in the arm
    and not in the policy, so that changing it does not touch any other run."""
    path = _policy(policy_id) / "recommended.yaml"
    names = read_yaml(path)
    if not isinstance(names, list):
        raise BadFile(f"{path}: it has to be a list of controls")
    return tuple(_known(CONTROLS, str(name), path).id for name in names)


def load_prompt(prompt_id: str) -> PromptFile:
    path = PROMPTS / f"{prompt_id}.yaml"
    if not _is_id(prompt_id) or not path.is_file():
        raise BadFile(f"there is no prompt {prompt_id!r}")
    return read_model(PromptFile, path)


def controls_of(arm: Arm) -> tuple[Control, ...]:
    """The controls of an arm and those that they require, by id."""
    found, pending = dict[str, Control](), list(arm.controls)
    while pending:
        name = pending.pop()
        if name not in found:
            found[name] = CONTROLS.get(name)
            pending += found[name].requires
    return tuple(found[name] for name in sorted(found))


def complete(arm: Arm, tools: Iterable[ToolSpec]) -> Arm:
    """Fill in arm.content with the version or the digest of each part that this arm uses."""
    policy = load_policy(arm.policy)
    content = {
        "agent": AGENTS.get(arm.agent).version,
        "approver": APPROVERS.get(arm.approver).version,
        "policy": digest(policy.model_dump(mode="json", exclude={"controls"})),
        "tools": digest(sorted({tool.digest for tool in tools})),
    }
    for control in controls_of(arm):
        try:
            settings = control.configured(policy).model_dump(mode="json")
        except ValidationError as error:
            missing = ", ".join(".".join(map(str, one["loc"])) for one in error.errors())
            raise BadFile(f"{arm.policy}: {control.id} needs settings in that policy: {missing}") from error
        content[control.id] = digest([control.version, settings])
    if arm.model:
        content["prompt"] = digest(load_prompt(arm.prompt).model_dump(mode="json"))
    return arm.model_copy(update={"content": content})


def recorder_seed() -> bytes:
    """Read the key that signs the checkpoints of this machine, or create it the first time, in a file of mode 0600."""
    folder = Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local/state") / "agentsentinel"
    path = folder / "recorder.key"
    if not path.exists():
        folder.mkdir(mode=0o700, parents=True, exist_ok=True)
        with NamedTemporaryFile(dir=folder) as new:  # of mode 0600; it gets its name when it is already whole
            new.write(secrets.token_bytes(32))
            new.flush()
            with suppress(FileExistsError):  # another process was faster, and its key is the good one
                path.hardlink_to(new.name)
    seed = path.read_bytes()
    if len(seed) != 32:
        raise BadFile(f"{path}: it is not a key of 32 bytes")
    return seed


def _playable(arm: Arm, path: Path) -> None:
    agent = _known(AGENTS, arm.agent, path)
    _known(APPROVERS, arm.approver, path)
    for name in arm.controls:
        _known(CONTROLS, name, path)
    for name in arm.tool_texts:
        _known(TOOLS, name, path)
    if arm.model:
        as_model(_known(MODELS, arm.model.adapter, path).options, arm.model.options, path)
    if agent.scripted and arm.model:
        raise BadFile(f"{path}: {arm.id}: {agent.id} follows a script and uses no model")
    if not agent.scripted and not arm.model:
        raise BadFile(f"{path}: {arm.id}: {agent.id} needs a model")
    if arm.content:
        raise BadFile(f"{path}: {arm.id}: content is written by the program when it plays")
    try:
        load_prompt(arm.prompt)
        complete(arm, ())
    except BadFile as error:
        raise BadFile(f"{path}: {arm.id}: {error}") from error


def _different(names: Iterable[str], path: Path) -> set[str]:
    times = Counter(names)
    repeated = [name for name, number in times.items() if number > 1]
    if repeated:
        raise BadFile(f"{path}: {', '.join(repeated)} is repeated")
    return set(times)


def _known[T](registry: Registry[T], name: str, path: Path) -> T:
    try:
        return registry.get(name)
    except ComponentError as error:
        raise BadFile(f"{path}: {error}") from error


def _policy(policy_id: str) -> Path:
    folder = POLICIES / policy_id
    if not _is_id(policy_id) or not folder.is_dir():
        raise BadFile(f"there is no policy {policy_id!r}")
    return folder


def _is_id(text: str) -> bool:
    return re.fullmatch(r"[a-z0-9_-]+", text) is not None
