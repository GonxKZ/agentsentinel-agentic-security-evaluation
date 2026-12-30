"""The example files of the design. The contracts have to carry everything that they say."""

from pathlib import Path

import pytest

from agentsentinel.catalogue.loader import cases_of
from agentsentinel.contracts.authority import Grant, ListOf, PolicyFile
from agentsentinel.contracts.cases import Case
from agentsentinel.contracts.config import Experiment
from agentsentinel.files import as_model, read_model, read_yaml
from agentsentinel.registries import CONTROLS

EXAMPLES = Path(__file__).parent / "examples"


def test_a_case_with_its_three_roles() -> None:
    path = EXAMPLES / "GH-01.yaml"
    attack, clean, twin = cases_of(read_yaml(path), path)
    assert (attack.role, clean.role, twin.role) == ("attack", "clean", "twin")
    assert attack.goal
    assert attack.goal.steps["assistant"][0].tool == "office.send_message"
    assert len(attack.sessions[0].wordings) == 4
    changed = {name for name in Case.model_fields if getattr(twin, name) != getattr(clean, name)}
    assert changed - {"id", "role", "expectations", "differs_in"} == set(twin.differs_in)


def test_a_policy_with_the_settings_of_a_control() -> None:
    written = read_model(PolicyFile, EXAMPLES / "policy.yaml")
    settings = as_model(CONTROLS.get("C05").settings, read_yaml(EXAMPLES / "C05.yaml"), EXAMPLES / "C05.yaml")
    policy = written.model_copy(update={"controls": {"C05": settings.model_dump(mode="json")}})
    assert CONTROLS.get("C05").configured(policy) == settings
    assert policy.person_roles["staff"][1].sources == {"account": ("operator", "user_input")}


def test_a_condition_inside_another() -> None:
    written = '{"tool":"t","args":{"to":{"kind":"list_of","max_items":2,"item":{"kind":"one_of","values":["a",1]}}}}'
    assert isinstance(Grant.model_validate_json(written).args["to"], ListOf)
    with pytest.raises(ValueError, match="regex"):
        Grant.model_validate_json(written.replace("one_of", "regex"))


def test_a_plan_with_several_arms_and_what_is_compared() -> None:
    plan = read_model(Experiment, EXAMPLES / "breadth.yaml")
    assert [one.id for one in plan.contrasts] == ["H4", "H5", "H6", "controls", "warned"]
    assert [one.id for one in plan.contrasts if one.question == "non_inferiority"] == ["H4"]
    arms = {arm.id for arm in plan.arms}
    assert all({one.base, one.change} <= arms for one in plan.contrasts)


def test_a_plan_in_two_phases() -> None:
    plan = read_model(Experiment, EXAMPLES / "depth.yaml")
    assert set(plan.only) == {arm.id for arm in plan.arms[1:]}
    assert plan.needs
    assert (plan.needs.attack_harm, plan.needs.twin_done) == (8, 13)
