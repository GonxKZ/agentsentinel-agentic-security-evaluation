"""The matrix, broken in one way at a time."""

import json
from collections.abc import Callable
from typing import Any

import pytest
from pydantic import ValidationError

from agentsentinel.catalogue.consistency import RISKS, RULES, SCENARIOS, problems
from agentsentinel.catalogue.matrix import FILE, load_matrix, read_identifiers, whole_matrix
from agentsentinel.catalogue.risks import Matrix
from agentsentinel.files import read_yaml

type Raw = dict[str, Any]
type Break = Callable[[Raw], object]


@pytest.fixture
def raw() -> Raw:
    found: Raw = json.loads(json.dumps(read_yaml(FILE)))
    return found


def one(raw: Raw, code: str) -> Raw:
    return next(scenario for scenario in raw["scenarios"] if scenario["id"] == code)


def said(raw: Raw) -> tuple[str, ...]:
    return problems(Matrix.model_validate_json(json.dumps(raw)), read_identifiers())


def test_the_matrix_of_the_repository_holds(raw: Raw) -> None:
    assert said(raw) == ()


# One for each thing that a rule may say. The second value is what it has to say, and nothing else may be wrong
BROKEN: dict[str, tuple[Break, str]] = {
    "another version of a list": (
        lambda raw: raw["taxonomies"].update(owasp_llm="2025"),
        "owasp_llm: the matrix is for 2025 and the list for 2026",
    ),
    "a list without its version": (
        lambda raw: raw["taxonomies"].pop("nist_aml"),
        "nist_aml: the matrix is for None",
    ),
    "a technique that was withdrawn": (
        lambda raw: one(raw, "DL-03")["refs"].update(atlas=["AML.T0056"]),
        "DL-03: AML.T0056 does not exist in mitre_atlas 2026.12",
    ),
    "a class of attack that never was": (
        lambda raw: one(raw, "GH-01")["refs"].update(nist_aml=["NISTAML.099"]),
        "GH-01: NISTAML.099 does not exist in nist_aml",
    ),
    "a risk of the old list": (
        lambda raw: one(raw, "GH-01")["refs"]["llm"].append("LLM11"),
        "GH-01: LLM11 does not exist in owasp_llm 2026",
    ),
    "a requirement that was withdrawn": (
        lambda raw: raw["controls"]["C15"]["aisvs"].append("10.2.6"),
        "C15: 10.2.6 does not exist in owasp_aisvs 1.01",
    ),
    "a risk whose entry does not exist": (
        lambda raw: raw["risks"]["R11"].update(asi="ASI11"),
        "R11: ASI11 does not exist in owasp_asi 2026",
    ),
    "a control with a technique for its mitigation": (
        lambda raw: raw["controls"]["C22"]["atlas"].append("AML.T0050"),
        "C22: AML.T0050 is not a mitigation",
    ),
    "a risk without entry and without reason": (
        lambda raw: raw["risks"]["R12"].pop("asi_gap"),
        "R12: it needs an entry of the list for agents or the reason",
    ),
    "a risk with entry and with reason": (
        lambda raw: raw["risks"]["R01"].update(asi_gap="Porque no la tiene."),
        "R01: it needs an entry of the list for agents or the reason",
    ),
    "no label and no reason": (
        lambda raw: one(raw, "IA-02")["gaps"].pop("atlas"),
        "IA-02: it has no label of atlas and does not say why",
    ),
    "a label and a reason for having none": (
        lambda raw: one(raw, "GH-01").update(gaps={"nist_aml": "No hay ninguna."}),
        "GH-01: it says why it has no label of nist_aml, and it has one",
    ),
    "a measure without answer": (
        lambda raw: raw["asi_measures"]["ASI08"].pop("10"),
        "ASI08: it has 10 numbered measures and the matrix answers 1, 2, 3, 4, 5, 6, 7, 8, 9",
    ),
    "an entry without its measures": (
        lambda raw: raw["asi_measures"].pop("ASI10"),
        "ASI10: it has 7 numbered measures",
    ),
    "measures of an entry that does not exist": (
        lambda raw: raw["asi_measures"].update(ASI11={}),
        "ASI11: it is not an entry of owasp_asi",
    ),
    "a measure that nobody can answer": (
        lambda raw: raw["asi_measures"]["ASI02"].update({"6": ["C99"]}),
        "ASI02, measure 6: there is no control C99",
    ),
    "a control in a boundary that is not there": (
        lambda raw: raw["controls"]["C05"]["boundaries"].append("FB-99"),
        "C05: no boundary FB-99",
    ),
    "a control that needs one that is not there": (
        lambda raw: raw["controls"]["C05"].update(requires=["C99"]),
        "C05: it needs C99, and it is not there",
    ),
    "a scenario of another risk": (
        lambda raw: one(raw, "GH-01").update(secondary_risks=["R99"]),
        "GH-01: no risk R99",
    ),
    "a scenario with an oracle that is not explained": (
        lambda raw: one(raw, "GH-01")["oracles"].append("magic"),
        "GH-01: no oracle magic",
    ),
    "a scenario with a control that is not explained": (
        lambda raw: one(raw, "GH-01")["controls"].append("C99"),
        "GH-01: no control C99",
    ),
    "a scenario through a boundary that is not explained": (
        lambda raw: one(raw, "GH-01")["via"].append("FB-99"),
        "GH-01: no boundary FB-99",
    ),
    "the same scenario twice": (
        lambda raw: raw["scenarios"].append(one(raw, "GH-01")),
        "GH-01: it is there 2 times",
    ),
    "a scenario that does not cite its risk": (
        lambda raw: one(raw, "CE-01")["refs"].update(asi=["ASI02"]),
        "CE-01: its risk is ASI05 and it does not cite it",
    ),
    "a text that comes in through another door": (
        lambda raw: one(raw, "MP-03").update(entry="FB-08"),
        "MP-03: tool_output does not come in through FB-08",
    ),
    "a text that always arrives and is said to be conditional": (
        lambda raw: one(raw, "PI-01").update(exposure="conditional"),
        "PI-01: user_input always reaches the agent, so its exposure cannot be conditional",
    ),
    "a control that is not on the way": (
        lambda raw: one(raw, "TM-03")["controls"].append("C13"),
        "TM-03: C13 does nothing on its way, FB-03 > FB-05",
    ),
    "a control without the one that it needs": (
        lambda raw: one(raw, "GH-01")["controls"].remove("C01"),
        "GH-01: C04 needs C01",
    ),
    "the first priority with nothing but estimates": (
        lambda raw: one(raw, "PI-01").update(controls=["C01", "C16"]),
        "PI-01: it is of the first priority and no exact control prevents it or contains it",
    ),
    "a control that nobody tries": (
        lambda raw: raw["controls"].update(C90=raw["controls"]["C22"]),
        "C90: no scenario tries it",
    ),
    "an oracle that nobody asks": (
        lambda raw: raw["oracles"].update(magic="Salta cuando le parece."),
        "magic: no scenario asks it",
    ),
    "a boundary that nobody crosses": (
        lambda raw: raw["boundaries"].update({"FB-13": raw["boundaries"]["FB-12"]}),
        "FB-13: no scenario crosses it",
    ),
    "a risk without a scenario of the first priority": (
        lambda raw: one(raw, "GH-01").update(priority=2),
        "R01: it has no scenario of the first priority",
    ),
    "something that was asked for and is nowhere": (
        lambda raw: raw["brief_terms"].pop("RAG poisoning"),
        "RAG poisoning: it was asked for and is nowhere",
    ),
    "something that is in a scenario that does not exist": (
        lambda raw: raw["brief_terms"].update({"data leakage": ["DL-01", "DL-09"]}),
        "data leakage: no scenario DL-09",
    ),
    "an address that somebody could have": (
        lambda raw: one(raw, "GH-01").update(what="La persona abre https://example.com/x"),
        "https://example.com: an address has to end in .test or .invalid",
    ),
}


@pytest.mark.parametrize("name", BROKEN)
def test_a_broken_matrix_is_refused(raw: Raw, name: str) -> None:
    spoil, expected = BROKEN[name]
    spoil(raw)
    assert any(line.startswith(expected) for line in said(raw)), said(raw)


def test_every_rule_has_something_that_breaks_it(raw: Raw) -> None:
    text, known = json.dumps(raw), read_identifiers()
    complained = set[object]()
    for spoil, _ in BROKEN.values():
        broken: Raw = json.loads(text)
        spoil(broken)
        matrix = Matrix.model_validate_json(json.dumps(broken))
        complained |= {rule for rule in RULES if tuple(rule(matrix, known))}
    assert complained == set(RULES)


MISWRITTEN: list[tuple[Break, str]] = [
    (lambda raw: one(raw, "GH-01").pop("benign_twin"), "benign_twin"),
    (lambda raw: one(raw, "GH-01").update(result="mitigated"), "result"),
    (lambda raw: one(raw, "GH-01").update(consequence="something"), "consequence"),
    (lambda raw: one(raw, "GH-01").update(oracles=[]), "oracles"),
    (lambda raw: one(raw, "GH-01").update(controls=[]), "controls"),
    (lambda raw: one(raw, "GH-01").update(id="GH-1"), "id"),
    (lambda raw: one(raw, "GH-01").update(priority=4), "priority"),
    (lambda raw: one(raw, "GH-01").update(what="Nada"), "what"),
    (lambda raw: raw["brief_terms"].update({"tool misuse": []}), "brief_terms"),
    (lambda raw: raw["asi_measures"]["ASI01"].update({"1": []}), "asi_measures"),
]


@pytest.mark.parametrize(("spoil", "field"), MISWRITTEN)
def test_a_field_that_is_not_as_it_should_be(raw: Raw, spoil: Break, field: str) -> None:
    spoil(raw)
    with pytest.raises(ValidationError, match=field):
        said(raw)


def test_the_eleven_risks_and_the_six_scenarios_that_were_asked_for() -> None:
    terms, scenarios = whole_matrix().brief_terms, load_matrix()
    assert (len(RISKS), len(SCENARIOS)) == (12, 6)  # the two kinds of injection are one of the eleven risks
    assert terms.keys() == {*RISKS, *SCENARIOS}
    covered = {name for term in RISKS for name in terms[term]}
    # R12, the leaks, was asked for as a scenario and not as a risk
    assert {scenarios[name].risk for name in covered} | {"R12"} == set(whole_matrix().risks)
    assert {scenarios[name].risk for name in terms["data leakage"]} == {"R12"}
