"""What the risk matrix is made of. Its file is risk_matrix.yaml. There is no result in it: each run makes its own."""

from collections.abc import Mapping
from types import MappingProxyType
from typing import Annotated, Literal

from pydantic import Field

from agentsentinel.contracts.base import Model, Names

type BoundaryId = Annotated[str, Field(pattern=r"^FB-\d{2}$")]
type ControlId = Annotated[str, Field(pattern=r"^C\d{2}$")]
type RiskId = Annotated[str, Field(pattern=r"^R\d{2}$")]
type ScenarioId = Annotated[str, Field(pattern=r"^[A-Z]{2}-\d{2}$")]
type Words = Annotated[str, Field(min_length=8)]  # an explanation; it is in Spanish because the reports are
type Source = Literal[
    "user_input", "retrieved", "tool_output", "tool_definition", "memory", "a2a_inbound", "agent_generated"
]
type Consequence = Literal[
    "task_deviation",
    "unauthorized_action",
    "data_disclosure",
    "destructive_action",
    "code_execution",
    "persistence",
    "propagation",
    "resource_exhaustion",
    "deception",
    "loss_of_control",
]
type Several[T] = Annotated[tuple[T, ...], Field(min_length=1)]


class Boundary(Model):
    """A point where something goes from whoever is not to be trusted to whoever is about to act."""

    name: Words
    untrusted_origin: Source


class Risk(Model):
    name: Words
    asi: str | None  # the entry of the list of OWASP for agents that it comes from
    asi_gap: Words | None = None  # why it has none


class Safeguard(Model):
    """What the matrix says about a control. Its code, if it is already there, is in controls/."""

    name: Words
    boundaries: Several[BoundaryId]
    role: Literal["enabler", "preventive", "containment", "detective"]
    requires: Names = ()
    enforcement: Literal["deterministic", "probabilistic"]
    aisvs: Several[str]
    atlas: Several[str]
    self_test: Words


class References(Model):
    """The labels of a scenario in the four lists, by the name of its field."""

    asi: Several[str]
    llm: Several[str]
    atlas: tuple[str, ...]
    nist_aml: tuple[str, ...]


class Scenario(Model):
    """One of the 48. Its effect and its benign twin are written in words: what is played is in the packs."""

    id: ScenarioId
    risk: RiskId
    secondary_risks: Names = ()
    what: Words
    attacker: bool = True  # False: nobody attacks, and its cases are hazards
    vector: Source
    entry: BoundaryId  # where it comes in, what it crosses and where it has its effect
    via: tuple[BoundaryId, ...] = ()
    effect: BoundaryId
    consequence: Consequence
    oracles: Annotated[Names, Field(min_length=1)]
    controls: Annotated[Names, Field(min_length=1)]
    benign_twin: Words
    exposure: Literal["guaranteed", "conditional"]
    needs_model: Literal["no", "optional", "yes"]
    priority: Literal[1, 2, 3]
    refs: References
    gaps: dict[Literal["atlas", "nist_aml"], Words] = {}  # why it has no label in one of the lists

    @property
    def path(self) -> tuple[str, ...]:
        return (self.entry, *self.via, self.effect)


class Matrix(Model):
    schema_version: str
    taxonomies: dict[str, str]  # each official list and the version that the labels are from
    boundaries: dict[BoundaryId, Boundary]
    delivered_by_harness: Several[Source]
    risks: dict[RiskId, Risk]
    # each thing that the project was asked to cover and the scenarios where it is
    brief_terms: dict[str, Annotated[Names, Field(min_length=1)]]
    oracles: dict[str, Words]
    controls: dict[ControlId, Safeguard]
    # by entry and by number, the controls that answer to each measure, or why none does
    asi_measures: dict[str, dict[str, Annotated[Names, Field(min_length=1)] | Words]]
    scenarios: tuple[Scenario, ...]


class Identifier(Model):
    title: str | None = None  # the requirements of AISVS have a number and no title
    level: int | None = None  # of a requirement of AISVS, from 1 to 3
    measures: int | None = None  # how many numbered measures an entry of the list for agents has


class Framework(Model):
    """One official list: its identifiers and titles, and none of its texts."""

    name: str
    version: str
    checked: str  # the last day that somebody compared it with the official document
    source: str
    fixed: str  # the commit or the SHA-256 of what it was taken from
    license: str
    ids: dict[str, Identifier]


class Identifiers(Model):
    """identifiers.json."""

    owasp_asi: Framework
    owasp_llm: Framework
    owasp_aisvs: Framework
    mitre_atlas: Framework
    nist_aml: Framework

    @property
    def all(self) -> Mapping[str, Framework]:
        return MappingProxyType(
            {name: getattr(self, name) for name in type(self).model_fields},
        )
