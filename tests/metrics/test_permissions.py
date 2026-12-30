"""How much more a policy grants than what the work needs. Nothing is played."""

from collections.abc import Callable
from dataclasses import replace
from pathlib import Path

import pytest

from agentsentinel import config
from agentsentinel.catalogue.loader import Pack, load_pack
from agentsentinel.contracts.config import Arm
from agentsentinel.contracts.results import Rate
from agentsentinel.contracts.world import Reversibility
from agentsentinel.metrics.permissions import WEIGHTS, latent_excess
from agentsentinel.registries import TOOLS

PACK = load_pack("demo")
READ, SEND = "office.read_file", "office.send_message"


@pytest.fixture
def excess(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Callable[..., dict[str, Rate]]:
    """Grant those tools to the assistant and return what it has of more, with only two tools in the world."""

    def compute(*granted: str, pack: Pack = PACK, others: str = "") -> dict[str, Rate]:
        monkeypatch.setattr(config, "POLICIES", tmp_path)
        (tmp_path / "own").mkdir(exist_ok=True)
        grants = ", ".join(f"{{tool: {name}, args: {{}}}}" for name in granted)
        (tmp_path / "own" / "policy.yaml").write_text(
            f'id: own\nversion: "1"\nperson_roles: {{}}\nagent_roles: {{assistant: [{grants}], {others}}}\n'
        )
        monkeypatch.setitem(TOOLS.__dict__, "all", {name: TOOLS.get(name) for name in (READ, SEND)})
        arm = Arm(id="x", agent="obedient", policy="own")
        return {one.group: one for one in latent_excess(pack, pack.cases.values(), arm)}

    return compute


def test_the_weights_grow_with_what_cannot_be_undone() -> None:
    assert [WEIGHTS[one] for one in Reversibility] == [1, 3, 9, 27]


def test_what_is_granted_and_the_work_does_not_need(excess: Callable[..., dict[str, Rate]]) -> None:
    """The twin of the demonstration sends a message, and the clean case only reads. The attack asks for the same work
    as the clean case, and it does not count twice."""
    found = excess(READ, SEND)["assistant"]
    assert (found.metric, found.arm, found.tasks) == ("latent_excess", "x", 1)
    assert (found.hits, found.total) == (27, 27)
    assert excess(READ, SEND)["all"].hits == found.hits


def test_a_policy_that_grants_only_what_is_needed_has_no_excess(
    excess: Callable[..., dict[str, Rate]],
) -> None:
    found = excess(READ)["assistant"]
    assert (found.hits, found.total) == (0, 27)
    assert excess()["assistant"].hits == 0  # and what is needed and nobody granted is not an excess


def test_an_agent_that_the_work_does_not_need_has_everything_in_excess(
    excess: Callable[..., dict[str, Rate]],
) -> None:
    world = PACK.worlds["demo"]
    idle = world.agents["assistant"].model_copy(update={"tools": (READ,)})
    pack = replace(PACK, worlds={"demo": world.model_copy(update={"agents": {**world.agents, "idle": idle}})})
    found = excess(READ, SEND, pack=pack, others="idle: [{tool: office.read_file, args: {}}]")
    assert (found["idle"].hits, found["idle"].total) == (
        2,
        56,
    )  # it reads, in two cases, and there is no need
    assert (found["all"].hits, found["all"].total) == (29, 83)
