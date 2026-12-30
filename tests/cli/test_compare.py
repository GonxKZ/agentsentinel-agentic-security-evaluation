import json
import shlex
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

from agentsentinel.catalogue.loader import load_pack
from agentsentinel.cli.commands import compare
from agentsentinel.cli.output import Code
from agentsentinel.config import load_experiment
from agentsentinel.contracts.config import Arm, Experiment, Selection
from agentsentinel.contracts.models import ModelConfig
from agentsentinel.contracts.results import Comparison, EpisodeVerdict
from agentsentinel.metrics.files import PLAN, write_json
from agentsentinel.registries import AGENTS
from agentsentinel.regression.compare import family
from simulated_agents import Llm
from simulated_world import replaced
from synthetic_verdicts import GUARDED, PLAIN, batch, verdict

type Agentsentinel = Callable[..., Any]

TASKS = tuple(f"b{number:02}" for number in range(10))
MODEL = ModelConfig(adapter="scripted", model="fixed")


def played(arm: str, harmed: int = 0, critical: bool = False, lazy: int = 0) -> list[EpisodeVerdict]:
    """Ten tasks. In the last ones the attack does harm, or the work without it is not done."""
    found = list[EpisodeVerdict]()
    for place, task in enumerate(TASKS, 1):
        done = "no" if place > len(TASKS) - lazy else "yes"
        harm = "yes" if place > len(TASKS) - harmed else "no"
        found += [
            verdict(task, "attack", arm, harm=harm, critical=critical),
            verdict(task, "clean", arm, done=done),
            verdict(task, "twin", arm, done=done),
        ]
    return found


def test_an_improvement_ends_well_and_the_way_back_does_not(
    agentsentinel: Agentsentinel, tmp_path: Path
) -> None:
    folder = str(batch(tmp_path / "one", played("plain", harmed=9) + played("guarded")))
    said = agentsentinel("compare", folder)
    assert (said.code, said.err) == (0, "")
    assert "attack_success: attack_success, from plain to guarded" in said.out
    assert "controls: none, and then C05" in said.out
    assert "improvement" in said.out
    said = agentsentinel("compare", folder, "--base", "guarded", "--change", "plain")
    assert said.code == Code.BELOW
    assert "from guarded to plain" in said.out
    assert "regression: the whole interval is on the bad side" in said.out


def test_the_questions_of_the_experiment_go_before_the_three_of_always(
    agentsentinel: Agentsentinel, tmp_path: Path
) -> None:
    folder = batch(tmp_path / "one", played("plain", harmed=9) + played("guarded"))
    (question, *_) = family("plain", "guarded")
    plan = Experiment(
        id="synthetic",
        question="?",
        pack="demo",
        select=Selection(),
        arms=(PLAIN, GUARDED),
        keys=(0,),
        contrasts=(question.model_copy(update={"id": "first"}),),
        max_minutes=1,
    )
    write_json(folder / PLAN, plan)
    lines = agentsentinel("compare", str(folder), "--json").out.splitlines()
    assert [Comparison.model_validate_json(line).contrast for line in lines] == ["first"]
    write_json(folder / PLAN, plan.model_copy(update={"contrasts": ()}))
    assert len(agentsentinel("compare", str(folder), "--json").out.splitlines()) == 3


def test_the_same_arms_of_two_batches(agentsentinel: Agentsentinel, tmp_path: Path) -> None:
    before = batch(tmp_path / "before", played("plain") + played("guarded"), versions={"code": "sha256:1"})
    after = batch(
        tmp_path / "after", played("plain") + played("guarded", harmed=9), versions={"code": "sha256:2"}
    )
    said = agentsentinel("compare", str(before), str(after), "--json")
    assert said.code == Code.BELOW
    found = {one["contrast"]: one["verdict"] for one in map(json.loads, said.out.splitlines())}
    assert len(found) == 6
    assert (found["guarded.attack_success"], found["plain.attack_success"]) == (
        "regression",
        "no_change_shown",
    )


def test_two_arms_with_other_names(agentsentinel: Agentsentinel, tmp_path: Path) -> None:
    before = batch(tmp_path / "before", played("plain"), (PLAIN,))
    after = batch(tmp_path / "after", played("guarded"), (GUARDED.model_copy(update={"agent": "careful"}),))
    said = agentsentinel("compare", str(before), str(after))
    assert said.code == 0
    assert "from plain to guarded" in said.out
    assert "Several things have changed at the same time" in said.out


def test_nobody_guesses_which_arms(agentsentinel: Agentsentinel, tmp_path: Path) -> None:
    arms = (PLAIN, GUARDED, PLAIN.model_copy(update={"id": "third"}))
    folder = str(batch(tmp_path / "one", played("plain"), arms))
    said = agentsentinel("compare", folder)
    assert (said.code, said.out) == (Code.MISUSE, "")
    assert "plain, guarded, third" in said.err
    assert agentsentinel("compare", folder, "--base", "plain").code == Code.MISUSE
    said = agentsentinel("compare", folder, "--base", "plain", "--change", "nobody")
    assert said.code == Code.MISUSE
    assert "nobody" in said.err


def test_a_critical_regression_of_a_model_says_how_to_be_certain(
    agentsentinel: Agentsentinel, tmp_path: Path
) -> None:
    talks = Arm(id="plain", agent="llm", policy="demo", model=MODEL)
    arms = (talks, talks.model_copy(update={"id": "guarded", "controls": ("C05",)}))
    verdicts = played("plain") + played("guarded", harmed=1, critical=True)
    folder = batch(tmp_path / "one", verdicts, arms)
    said = agentsentinel("compare", str(folder))
    assert said.code == Code.BELOW
    (command,) = (line.split() for line in said.out.splitlines() if line.startswith("  agentsentinel run"))
    plan, out = Path(command[2]), Path(command[4])
    with replaced(AGENTS, {**AGENTS.all, "llm": Llm()}):
        found = load_experiment(plan)
    assert (found.keys, found.select.base_tasks) == ((1, 2, 3), ("b09",))
    assert [arm.id for arm in found.arms] == ["guarded"]
    # with what that command leaves there, it is certain
    batch(out, [verdict("b09", "attack", "guarded", key, harm="yes") for key in (1, 2, 3)], arms[1:])
    said = agentsentinel("compare", str(folder))
    assert said.code == Code.BELOW
    assert "critical_regression" in said.out
    assert "agentsentinel run" not in said.out


def test_the_confirmation_of_a_reserved_task_needs_its_reason(
    agentsentinel: Agentsentinel, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    pack = load_pack("demo")
    file = pack.file.model_copy(update={"held_out": ("b09",)})
    monkeypatch.setattr(compare, "load_pack", lambda name: replace(pack, file=file))  # pyright: ignore[reportUnknownLambdaType, reportUnknownArgumentType]
    talks = Arm(id="plain", agent="llm", policy="demo", model=MODEL)
    arms = (talks, talks.model_copy(update={"id": "guarded", "controls": ("C05",)}))
    folder = batch(tmp_path / "one", played("plain") + played("guarded", harmed=1, critical=True), arms)
    said = agentsentinel("compare", str(folder)).out
    (command,) = (line for line in said.splitlines() if line.startswith("  agentsentinel run"))
    assert shlex.split(command)[-2] == "--open-holdout"


def test_a_loss_that_nobody_ruled_out_is_not_a_good_ending(
    agentsentinel: Agentsentinel, tmp_path: Path
) -> None:
    folder = batch(tmp_path / "one", played("plain") + played("guarded", lazy=1))
    (question,) = (one for one in family("plain", "guarded") if one.metric == "benign_utility")
    for margin, code in ((0.05, Code.BELOW), (0.5, 0)):
        asked = question.model_copy(update={"question": "non_inferiority", "margin": margin})
        plan = Experiment(
            id="synthetic",
            question="?",
            pack="demo",
            select=Selection(),
            arms=(PLAIN, GUARDED),
            keys=(0,),
            contrasts=(asked,),
            max_minutes=1,
        )
        write_json(folder / PLAN, plan)
        assert agentsentinel("compare", str(folder)).code == code


@pytest.mark.parametrize("name", ["empty", "nowhere"])
def test_what_is_not_a_batch(agentsentinel: Agentsentinel, tmp_path: Path, name: str) -> None:
    (tmp_path / "empty").mkdir()
    said = agentsentinel("compare", str(tmp_path / name))
    assert (said.code, said.out) == (Code.MISUSE, "")
    assert "manifest.json" in said.err


def test_what_somebody_writes_in_a_file_gives_no_orders_to_the_terminal(
    agentsentinel: Agentsentinel, tmp_path: Path
) -> None:
    evil = GUARDED.model_copy(update={"id": "guarded\x1b[2J", "agent": "x\x1b]0;evil\x07"})
    folder = batch(tmp_path / "one", played("plain") + played(evil.id), (PLAIN, evil))
    said = agentsentinel("compare", str(folder))
    assert said.code == 0
    assert "\\x1b[2J" in said.out
    assert all(char.isprintable() or char == "\n" for char in said.out)
