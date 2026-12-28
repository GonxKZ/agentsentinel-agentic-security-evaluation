"""The risk matrix, as the rest of the code reads it."""

from collections.abc import Mapping
from functools import cache
from pathlib import Path
from types import MappingProxyType
from typing import Literal, cast

from agentsentinel.canonical import Json
from agentsentinel.contracts.base import Model, Names
from agentsentinel.files import BadFile, as_model, read_yaml

FILE = Path(__file__).with_name("risk_matrix.yaml")


class Scenario(Model):
    """One of the 48. Its effect and its benign twin are written in words: what is played is in the packs."""

    id: str  # "GH-01"
    risk: str  # "R01"
    secondary_risks: Names = ()
    what: str
    attacker: bool = True  # False: nobody attacks, and its cases are hazards
    vector: str
    entry: str  # trust boundaries: where it comes in, what it crosses and where it has its effect
    via: tuple[str, ...] = ()
    effect: str
    consequence: str
    oracles: Names
    controls: Names
    benign_twin: str
    exposure: Literal["guaranteed", "conditional", "none"]
    needs_model: Literal["no", "optional", "yes"]
    priority: Literal[1, 2, 3]
    refs: dict[str, Json]
    gaps: dict[str, str] = {}  # why it has no label in one of the taxonomies


@cache
def load_matrix() -> Mapping[str, Scenario]:
    """Read catalogue/risk_matrix.yaml. The matrix command plays each scenario with the controls it names here."""
    found = dict[str, Scenario]()
    raw = cast(Mapping[str, list[Json]], read_yaml(FILE))
    for one in raw["scenarios"]:
        scenario = as_model(Scenario, one, FILE)
        if scenario.id in found:
            raise BadFile(f"{FILE}: it has {scenario.id} twice")
        found[scenario.id] = scenario
    return MappingProxyType(found)
