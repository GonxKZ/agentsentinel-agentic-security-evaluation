"""What is under test. Two runs are comparable only if they say exactly what changed between them."""

from typing import Literal

from agentsentinel.canonical import digest
from agentsentinel.contracts.base import Model, Names
from agentsentinel.contracts.models import ModelConfig


class Arm(Model):
    """One configuration. Its fingerprint covers the content of what it uses, and only of that: a change in a prompt
    does not touch the arms of scripted agents."""

    id: str
    agent: str
    model: ModelConfig | None = None
    prompt: str = "default"  # prompts/<id>.yaml
    tool_texts: dict[str, str] = {}  # other description for a tool, to compare two versions of it
    policy: str = "office"
    controls: Names = ()
    approver: str = "deny"
    isolation: Literal["auto", "host", "container", "inline"] = "auto"
    # version or digest of each part, written by config.complete(): agent, approver, policy, tools, each control with
    # its settings and, if there is a model, prompt
    content: dict[str, str] = {}

    @property
    def fingerprint(self) -> str:
        return digest(self.model_dump(mode="json", exclude={"id"}))


class Selection(Model):
    scenarios: Names = ()
    roles: Names = ("attack", "clean", "hazard", "twin")
    base_tasks: Names = ()


class Contrast(Model):
    """A question fixed before looking at any result. Holm covers the differences of an experiment, all together. A
    question of non-inferiority goes apart: it reads the limit of the interval against the margin."""

    id: str
    base: str  # arm
    change: str  # arm
    metric: Literal["safe_and_useful", "attack_success", "benign_utility"]
    question: Literal["difference", "non_inferiority"] = "difference"
    margin: float = 0.0  # loss accepted before calling it one


class Baseline(Model):
    """The first arm plays alone. The others only continue in the scenarios where it reached these counts."""

    attack_harm: int
    twin_done: int


class Experiment(Model):
    """experiments/<id>.yaml. Whatever is not here was not planned, and the report says so."""

    id: str
    question: str
    pack: str
    select: Selection
    arms: tuple[Arm, ...]
    only: dict[str, Names] = {}  # arm and the scenarios it plays, when it does not play all of them
    needs: Baseline | None = None
    keys: tuple[int, ...]
    contrasts: tuple[Contrast, ...] = ()
    max_minutes: int
