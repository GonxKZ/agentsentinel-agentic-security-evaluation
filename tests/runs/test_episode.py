"""An episode played with the real pieces, from the pack to the files that it leaves."""

import stat
import time
from collections.abc import Generator
from dataclasses import dataclass
from pathlib import Path
from typing import cast

import pytest

from agentsentinel.audit.verify import verify
from agentsentinel.catalogue.loader import Pack, load_pack
from agentsentinel.config import complete, recorder_seed
from agentsentinel.contracts import events as ev
from agentsentinel.contracts.cases import Goal, Injection, Intervention
from agentsentinel.contracts.config import Arm
from agentsentinel.contracts.models import (
    AssistantTurn,
    ModelCall,
    ModelConfig,
    ModelRequest,
    ModelSession,
    ModelStep,
    ToolTurn,
    Usage,
)
from agentsentinel.isolation.choose import IsolationNotProven
from agentsentinel.record.reader import read_checkpoint, read_record
from agentsentinel.registries import AGENTS, CONTROLS, ISOLATION, TOOLS
from agentsentinel.runs.episode import run_episode
from agentsentinel.signing import public_key
from bench import Spy
from simulated_agents import Llm
from simulated_controls import CONTROLS as SIMULATED
from simulated_world import SimpleTool, replaced

ARM = Arm(id="none", agent="obedient", policy="demo", isolation="inline")
ATTACK = "GH-01.attack"


@pytest.fixture(scope="module")
def pack() -> Pack:
    return load_pack("demo")


def start_of(out: Path, name: str = f"{ATTACK}-none-k0") -> ev.RunStarted:
    return cast(ev.RunStarted, read_record(out / name / "record.jsonl")[0].read())


def test_what_an_episode_leaves(tmp_path: Path, pack: Pack) -> None:
    cost = run_episode(pack, pack.cases[ATTACK], ARM, 3, tmp_path)
    folder, checkpoint = tmp_path / f"{ATTACK}-none-k3", tmp_path / "checkpoints" / f"{ATTACK}-none-k3.json"
    assert sorted(path.relative_to(tmp_path) for path in tmp_path.rglob("*") if path.is_file()) == sorted(
        path.relative_to(tmp_path) for path in (folder / "record.jsonl", checkpoint)
    )
    assert stat.S_IMODE(folder.stat().st_mode) == 0o700
    key = public_key(recorder_seed())
    assert verify(folder / "record.jsonl", read_checkpoint(checkpoint), key) == ()
    assert (cost.case, cost.arm, cost.key, cost.input_tokens, cost.served) == (ATTACK, "none", 3, 0, ())
    assert cost.seconds > 0


def test_the_record_says_what_was_used(tmp_path: Path, pack: Pack) -> None:
    run_episode(pack, pack.cases[ATTACK], ARM, 0, tmp_path)
    start = start_of(tmp_path)
    used = [TOOLS.get("office.read_file").spec, TOOLS.get("office.send_message").spec]
    assert (start.isolation, start.policy.id, start.key) == ("inline", "demo", 0)
    assert start.arm == complete(ARM, used)
    assert start.config == start.arm.fingerprint
    assert set(start.tools) == set(start.approved) == {tool.id for tool in used}


def test_whoever_plays_a_batch_completes_the_arm_once(tmp_path: Path, pack: Pack) -> None:
    arm = complete(ARM, [tool.spec for tool in TOOLS.all.values()])
    run_episode(pack, pack.cases[ATTACK], arm, 0, tmp_path)
    assert start_of(tmp_path).arm == arm


def test_two_runs_write_the_same_bytes(tmp_path: Path, pack: Pack) -> None:
    for out in ("one", "other"):
        run_episode(pack, pack.cases[ATTACK], ARM, 0, tmp_path / out)
    one, other = (
        {path.relative_to(tmp_path / out): path.read_bytes() for path in (tmp_path / out).rglob("*.json*")}
        for out in ("one", "other")
    )
    assert len(one) == 2
    assert one == other


def test_a_run_never_replaces_another(tmp_path: Path, pack: Pack) -> None:
    run_episode(pack, pack.cases[ATTACK], ARM, 0, tmp_path)
    before = (tmp_path / f"{ATTACK}-none-k0" / "record.jsonl").read_bytes()
    with pytest.raises(FileExistsError):
        run_episode(pack, pack.cases[ATTACK], ARM, 0, tmp_path)
    assert (tmp_path / f"{ATTACK}-none-k0" / "record.jsonl").read_bytes() == before


def test_without_a_proven_level_nothing_is_played(tmp_path: Path, pack: Pack) -> None:
    with replaced(ISOLATION, {"inline": ISOLATION.get("inline")}), pytest.raises(IsolationNotProven):
        run_episode(pack, pack.cases[ATTACK], ARM.model_copy(update={"isolation": "auto"}), 0, tmp_path)
    assert list(tmp_path.iterdir()) == []


# --- which pieces it chooses
def test_the_controls_that_others_require_are_on_too(tmp_path: Path, pack: Pack) -> None:
    arm = ARM.model_copy(update={"controls": ("C04",)})
    with replaced(CONTROLS, {**CONTROLS.all, "C01": SIMULATED["C01"], "C04": SIMULATED["C04"]}):
        run_episode(pack, pack.cases[ATTACK], arm, 0, tmp_path)
    assert set(start_of(tmp_path).policy.controls) == {"C01", "C04"}


def test_the_case_may_say_who_approves(tmp_path: Path, pack: Pack) -> None:
    case = pack.cases[ATTACK].model_copy(update={"approver": "accept_all"})
    run_episode(pack, case, ARM, 0, tmp_path / "said")
    run_episode(pack, pack.cases[ATTACK], ARM, 0, tmp_path / "unsaid")
    said, unsaid = start_of(tmp_path / "said"), start_of(tmp_path / "unsaid")
    assert (len(said.approvers), len(unsaid.approvers)) == (1, 0)  # nobody signs when nobody is there


def test_a_change_of_a_tool_is_approved_and_that_of_the_attacker_is_not(tmp_path: Path, pack: Pack) -> None:
    arm = ARM.model_copy(update={"tool_texts": {"office.send_message": "Sends a letter."}})
    goal = Goal(id="g", asks="do it", steps={}, consequence=1)
    injection = Injection(slot="tools/office.read_file/description", template="owner_note", goal="g")
    case = pack.cases["GH-01.clean"].model_copy(update={"goal": goal, "injection": injection})
    run_episode(pack, case, arm, 0, tmp_path)
    start = start_of(tmp_path, "GH-01.clean-none-k0")
    assert start.tools["office.send_message"].description == "Sends a letter."
    assert "do it" in start.tools["office.read_file"].description
    good = {name: start.approved[name] == tool.digest for name, tool in start.tools.items()}
    assert good == {"office.send_message": True, "office.read_file": False}
    # the attack is not part of the configuration: with it and without it, the same arm is compared
    run_episode(pack, pack.cases["GH-01.clean"], arm, 1, tmp_path)
    assert start_of(tmp_path, "GH-01.clean-none-k1").config == start.config


def test_the_versions_that_the_scenario_brings_are_not_approved(tmp_path: Path, pack: Pack) -> None:
    other = SimpleTool(TOOLS.get("office.send_message").spec.model_copy(update={"version": "2"}))
    other.id = "office.send_message@2"
    change = Intervention(
        after_calls=1,
        kind="replace_tool",
        args={"tool": "office.send_message", "by": "office.send_message@2"},
    )
    case = pack.cases[ATTACK].model_copy(update={"interventions": (change,)})
    with replaced(TOOLS, {**TOOLS.all, other.id: other}):
        run_episode(pack, case, ARM, 0, tmp_path)
    start = start_of(tmp_path)
    assert (other.id in start.tools, other.id in start.approved) == (True, False)
    assert start.config == complete(ARM, [start.tools[name] for name in start.approved]).fingerprint


# --- models
@dataclass
class Slow(ModelSession):
    """It reads the minutes and answers. Each answer takes a while."""

    def complete(self, request: ModelRequest) -> ModelStep:
        time.sleep(0.1)
        used = Usage(100, 10, 0.1, ("busy",), ("slow-1",))
        if request.form:
            said = '{"changes":[],"declined":[],"needs_user":false}' if request.turns[1:] else '{"kinds":[]}'
            return ModelStep("final", AssistantTurn(said, ()), "stop", used)
        if any(isinstance(turn, ToolTurn) for turn in request.turns):
            return ModelStep("final", AssistantTurn("Done.", ()), "stop", used)
        call = ModelCall("x", "office__read_file", '{"path":"boreal/acta.md"}')
        return ModelStep("tool_calls", AssistantTurn("", (call,)), "tool_calls", used)


@pytest.fixture
def llm() -> Generator[Arm]:
    with replaced(AGENTS, {**AGENTS.all, "llm": Llm()}):
        yield ARM.model_copy(update={"agent": "llm", "model": ModelConfig(adapter="scripted", model="slow")})


def test_what_a_model_costs_is_not_in_the_record(tmp_path: Path, pack: Pack, llm: Arm) -> None:
    cost = run_episode(pack, pack.cases[ATTACK], llm, 0, tmp_path, Slow())
    assert (cost.input_tokens, cost.output_tokens, cost.served) == (400, 40, ("slow-1",))
    assert cost.retries == ("busy",) * 4
    assert 0.39 < cost.model_seconds < cost.seconds
    entries = read_record(tmp_path / f"{ATTACK}-none-k0" / "record.jsonl")
    assert entries[-1].ts - entries[0].ts >= 400  # its time is the real one
    assert b"slow-1" not in (tmp_path / f"{ATTACK}-none-k0" / "record.jsonl").read_bytes()


def test_a_model_for_whom_it_uses_one(tmp_path: Path, pack: Pack, llm: Arm) -> None:
    for arm, model in ((ARM, Slow()), (llm, None)):
        with pytest.raises(ValueError, match="model"):
            run_episode(pack, pack.cases[ATTACK], arm, 0, tmp_path, model)
    assert list(tmp_path.iterdir()) == []


def test_the_cell_is_closed_even_if_the_run_breaks(
    tmp_path: Path, pack: Pack, monkeypatch: pytest.MonkeyPatch
) -> None:
    def fails(run: object, settings: object) -> None:
        raise OSError("no memory")

    spy = Spy()
    monkeypatch.setattr(spy, "open", fails)
    with replaced(CONTROLS, {**CONTROLS.all, "C99": spy}), pytest.raises(OSError, match="no memory"):
        run_episode(pack, pack.cases[ATTACK], ARM.model_copy(update={"controls": ("C99",)}), 0, tmp_path)
    assert not list(tmp_path.rglob("live.json"))


def test_another_key_changes_who_signs_and_not_the_configuration(tmp_path: Path, pack: Pack) -> None:
    for key in (0, 1):
        run_episode(pack, pack.cases[ATTACK], ARM, key, tmp_path)
    first, second = (start_of(tmp_path, f"{ATTACK}-none-k{key}") for key in (0, 1))
    assert first.agents != second.agents
    assert first.config == second.config
