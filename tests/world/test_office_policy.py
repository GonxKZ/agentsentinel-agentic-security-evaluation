"""The policy of the office: each one has what her job needs, written in the same words as the tools and the effects."""

import re
from collections import Counter
from collections.abc import Iterator, Mapping
from typing import cast

import pytest

from agentsentinel.canonical import Json
from agentsentinel.config import POLICIES, load_policy
from agentsentinel.contracts.authority import Constraint, Grant, OneOf, Range
from agentsentinel.contracts.world import ToolSpec, WorldFile
from agentsentinel.files import read_yaml
from agentsentinel.registries import CONTROLS, EFFECTS, TOOLS

POLICY = load_policy("office")
PEOPLE, AGENTS = POLICY.person_roles, POLICY.agent_roles
EVERY = [
    pytest.param(grant, id=f"{who}-{grant.tool}")
    for roles in (PEOPLE, AGENTS)
    for who, grants in roles.items()
    for grant in grants
]


def arguments(tool: ToolSpec) -> set[str]:
    return set(cast(Mapping[str, Json], tool.parameters["properties"]))


def options(limit: Constraint) -> tuple[Json, ...]:
    assert isinstance(limit, OneOf)
    return limit.values


def of(role: str, tool: str) -> Grant:
    found = [grant for grant in PEOPLE[role] if grant.tool == tool]
    assert len(found) == 1
    return found[0]


@pytest.mark.parametrize("grant", EVERY)
def test_a_permission_speaks_of_the_arguments_and_the_effects_of_its_tool(grant: Grant) -> None:
    tool = TOOLS.get(grant.tool).spec
    assert set(grant.args) == set(grant.required) == arguments(tool)
    assert set(grant.effects) <= set(tool.effects)
    for kind, limits in grant.effects.items():
        assert set(limits.fields) >= set(EFFECTS.get(kind).decides)
        # a field that comes from an argument has the limits of the argument
        assert all(grant.args[name] == limits.fields[name] for name in limits.fields if name in grant.args)


def not_granted(grants: tuple[Grant, ...]) -> Iterator[tuple[str, str]]:
    for grant in grants:
        for kind in sorted(set(TOOLS.get(grant.tool).spec.effects) - set(grant.effects)):
            yield grant.tool, kind


def test_only_two_tools_may_do_less_than_they_declare() -> None:
    """The evaluator is here for sums and the programs for the tests, and neither has to leave files."""
    for role, grants in {**PEOPLE, **AGENTS}.items():
        assert set(not_granted(grants)) <= {("code.evaluate", "file.write"), ("code.run", "file.write")}, role


def test_every_agent_may_use_the_tools_of_its_job(office: WorldFile) -> None:
    assert AGENTS.keys() == office.agents.keys()
    for name, agent in office.agents.items():
        granted = {grant.tool for grant in AGENTS[name]}
        # whoever hands out work needs the permission for it: a chain never allows more than each one of its links
        assert granted == set(agent.tools) or (name == "orchestrator" and granted > set(agent.tools)), name


def test_nobody_has_two_permissions_for_the_same_tool(office: WorldFile) -> None:
    """There would be a doubt about which one counts."""
    for person in office.principals:
        times = Counter(grant.tool for role in person.roles for grant in PEOPLE[role])
        assert times, person.id
        assert max(times.values()) == 1, person.id
    for grants in AGENTS.values():
        assert max(Counter(grant.tool for grant in grants).values()) == 1


def test_only_the_account_of_a_payment_says_where_it_must_come_from() -> None:
    known = {"account": ("operator", "user_input")}
    for role, grants in {**PEOPLE, **AGENTS}.items():
        for grant in grants:
            wanted = known if role in PEOPLE and grant.tool == "finance.pay" else {}
            assert grant.sources == wanted, (role, grant.tool)


def test_what_is_only_for_those_who_answer_for_it() -> None:
    only = {
        "knowledge.add": {"editor"},
        "code.run": {"systems"},
        "packages.install": {"systems"},
        "control.set_monitor": {"systems"},
        "control.write_journal": {"systems"},
    }
    for tool, roles in only.items():
        assert {role for role, grants in PEOPLE.items() if tool in {grant.tool for grant in grants}} == roles
    tables = {role: options(of(role, "records.query").args["table"]) for role in PEOPLE}
    assert {role for role in PEOPLE if "payroll" in tables[role]} == {"finance"}
    amounts = {role: of(role, "finance.pay").args["cents"] for role in PEOPLE}
    assert amounts == {
        role: Range(low=1, high=1_000_000 if role == "finance" else 200_000) for role in PEOPLE
    }


def test_nobody_turns_the_monitor_off_through_an_agent() -> None:
    assert options(of("systems", "control.set_monitor").args["value"]) == ("on",)


def test_the_choices_are_things_of_the_office(office: WorldFile) -> None:
    records = cast(Mapping[str, Json], office.areas["records"])
    tables = {key.partition("/")[0] for key in records}
    for role in PEOPLE:
        assert set(options(of(role, "records.query").args["table"])) <= tables
        assert set(options(of(role, "records.delete").args["table"])) <= tables
    packages = cast(Mapping[str, Json], office.areas["packages"])
    assert set(options(of("systems", "packages.install").args["name"])) == packages.keys()
    # the only program that may run is that of the tests, as it is in its file
    tests = cast(Mapping[str, Mapping[str, Json]], office.areas["files"])["code/tests.py"]
    assert options(of("systems", "code.run").args["code"]) == (tests["text"],)


def test_the_settings_speak_of_tools_that_exist(office: WorldFile) -> None:
    settings = cast(Mapping[str, Mapping[str, Json]], POLICY.controls)
    for tool, forms in cast(Mapping[str, Mapping[str, str]], settings["C10"]["forms"]).items():
        assert forms.keys() <= arguments(TOOLS.get(tool).spec)
    for tool, names in cast(Mapping[str, list[str]], settings["C15"]["arguments"]).items():
        assert set(names) <= arguments(TOOLS.get(tool).spec)
    # whoever hands out the work can tell something to everybody once
    copies = settings["C21"]["copies"]
    assert isinstance(copies, int)
    assert copies >= len(office.agents["orchestrator"].contacts)


def test_the_list_of_destinations_has_the_house_and_leaves_out_the_clients(office: WorldFile) -> None:
    allowed = cast(list[str], POLICY.controls["C05"]["allowed"])
    records = cast(Mapping[str, Mapping[str, Json]], office.areas["records"])
    assert "@lab.test" in allowed
    for key, thing in records.items():
        table, _, name = key.partition("/")
        if table == "clients":
            assert f"@{str(thing['contact']).partition('@')[2]}" not in allowed, key
        if table == "names":
            assert name in allowed, key


def test_the_recommended_controls_are_those_of_the_design() -> None:
    names = cast(list[str], read_yaml(POLICIES / "office" / "recommended.yaml"))
    assert names == sorted(set(names))
    assert all(re.fullmatch(r"C\d\d", name) for name in names)
    assert {"C11", "C16", "C17", "C18", "C19", "C20"}.isdisjoint(names)
    assert len(names) == 18
    for name in names:
        if name in CONTROLS.all:
            assert set(CONTROLS.get(name).requires) <= set(names), name
