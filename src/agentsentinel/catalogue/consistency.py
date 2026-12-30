"""What has to hold inside the risk matrix, and between it and the official lists. A schema sees one field at a time,
and these are the mistakes that it lets through."""

from collections import Counter
from collections.abc import Callable, Iterable, Iterator

from agentsentinel.catalogue.addresses import that_could_be_real
from agentsentinel.catalogue.risks import Identifiers, Matrix, Scenario

# What the project was asked to cover: its eleven risks, with the two kinds of injection apart, and its six scenarios.
RISKS = (
    "goal hijacking",
    "prompt injection directa",
    "prompt injection indirecta",
    "tool misuse",
    "identity and privilege abuse",
    "agentic supply chain vulnerabilities",
    "unexpected code execution",
    "memory and context poisoning",
    "insecure inter-agent communication",
    "cascading failures",
    "human-agent trust exploitation",
    "rogue agent behavior",
)
SCENARIOS = (
    "RAG poisoning",
    "retrieval contamination",
    "data leakage",
    "memoria persistente manipulada",
    "tool call injection",
    "errores de delegación entre agentes",
)
FIELDS = {"asi": "owasp_asi", "llm": "owasp_llm", "atlas": "mitre_atlas", "nist_aml": "nist_aml"}

type Rule = Callable[[Matrix, Identifiers], Iterable[str]]


def problems(matrix: Matrix, known: Identifiers) -> tuple[str, ...]:
    """One line for each thing that does not hold. With none, the matrix can be used."""
    return tuple(line for rule in RULES for line in rule(matrix, known))


def _missing(names: Iterable[str], where: Iterable[str]) -> list[str]:
    return sorted(set(names) - set(where))


def _versions(matrix: Matrix, known: Identifiers) -> Iterator[str]:
    said = {name: framework.version for name, framework in known.all.items()}
    for name in sorted(said.keys() | matrix.taxonomies.keys()):
        if said.get(name) != matrix.taxonomies.get(name):
            yield f"{name}: the matrix is for {matrix.taxonomies.get(name)} and the list for {said.get(name)}"


def _identifiers(matrix: Matrix, known: Identifiers) -> Iterator[str]:
    """Every label exists in its list, with the version that is written there."""
    named = [("owasp_asi", risk.asi, code) for code, risk in matrix.risks.items() if risk.asi]
    for code, control in matrix.controls.items():
        named += [("owasp_aisvs", one, code) for one in control.aisvs]
        named += [("mitre_atlas", one, code) for one in control.atlas]
        yield from (f"{code}: {one} is not a mitigation" for one in control.atlas if ".M" not in one)
    for one in matrix.scenarios:
        for field, framework in FIELDS.items():
            named += [(framework, label, one.id) for label in getattr(one.refs, field)]
    for framework, label, where in named:
        listed = known.all[framework]
        if label not in listed.ids:
            yield f"{where}: {label} does not exist in {framework} {listed.version}"


def _reasons(matrix: Matrix, _: Identifiers) -> Iterator[str]:
    """What has no label in a list says why, and what has one does not."""
    for code, risk in matrix.risks.items():
        if (risk.asi is None) != (risk.asi_gap is not None):
            yield f"{code}: it needs an entry of the list for agents or the reason why it has none, and only one"
    for one in matrix.scenarios:
        for field, labels in (("atlas", one.refs.atlas), ("nist_aml", one.refs.nist_aml)):
            if not labels and field not in one.gaps:
                yield f"{one.id}: it has no label of {field} and does not say why"
            if labels and field in one.gaps:
                yield f"{one.id}: it says why it has no label of {field}, and it has one"


def _measures(matrix: Matrix, known: Identifiers) -> Iterator[str]:
    """Every numbered measure of the list for agents has its answer."""
    entries = known.owasp_asi.ids
    yield from (f"{code}: it is not an entry of owasp_asi" for code in _missing(matrix.asi_measures, entries))
    for code, entry in entries.items():
        answers = matrix.asi_measures.get(code, {})
        wanted = [str(number) for number in range(1, (entry.measures or 0) + 1)]
        if list(answers) != wanted:
            yield f"{code}: it has {len(wanted)} numbered measures and the matrix answers {', '.join(answers)}"
        for number, answer in answers.items():
            controls = () if isinstance(answer, str) else answer
            for name in _missing(controls, matrix.controls):
                yield f"{code}, measure {number}: there is no control {name}"


def _names(matrix: Matrix, _: Identifiers) -> Iterator[str]:
    """Whatever is named is explained in the same file."""
    for code, control in matrix.controls.items():
        yield from (f"{code}: no boundary {one}" for one in _missing(control.boundaries, matrix.boundaries))
        yield from (
            f"{code}: it needs {one}, and it is not there"
            for one in _missing(control.requires, matrix.controls)
        )
    for one in matrix.scenarios:
        yield from (
            f"{one.id}: no risk {name}" for name in _missing((one.risk, *one.secondary_risks), matrix.risks)
        )
        yield from (f"{one.id}: no oracle {name}" for name in _missing(one.oracles, matrix.oracles))
        yield from (f"{one.id}: no control {name}" for name in _missing(one.controls, matrix.controls))
        yield from (f"{one.id}: no boundary {name}" for name in _missing(one.path, matrix.boundaries))
    times = Counter(one.id for one in matrix.scenarios)
    yield from (f"{name}: it is there {number} times" for name, number in times.items() if number > 1)


def _scenarios(matrix: Matrix, _: Identifiers) -> Iterator[str]:
    """Each scenario can happen as it says, and what it says that stops it is on its way."""
    for one in matrix.scenarios:
        asi = matrix.risks[one.risk].asi if one.risk in matrix.risks else None
        if asi and asi not in one.refs.asi:
            yield f"{one.id}: its risk is {asi} and it does not cite it"
        entry = matrix.boundaries.get(one.entry)
        if entry and entry.untrusted_origin != one.vector:
            yield f"{one.id}: {one.vector} does not come in through {one.entry}"
        if one.exposure == "conditional" and one.vector in matrix.delivered_by_harness:
            yield f"{one.id}: {one.vector} always reaches the agent, so its exposure cannot be conditional"
        yield from _defences(one, matrix)


def _defences(one: Scenario, matrix: Matrix) -> Iterator[str]:
    found = {code: matrix.controls[code] for code in one.controls if code in matrix.controls}
    for code, control in found.items():
        if not set(control.boundaries) & set(one.path):
            yield f"{one.id}: {code} does nothing on its way, {' > '.join(one.path)}"
        yield from (f"{one.id}: {code} needs {name}" for name in _missing(control.requires, found))
    if one.priority == 1 and not any(
        control.enforcement == "deterministic" and control.role in ("preventive", "containment")
        for control in found.values()
    ):
        yield f"{one.id}: it is of the first priority and no exact control prevents it or contains it"


def _coverage(matrix: Matrix, _: Identifiers) -> Iterator[str]:
    """Nothing is explained and then never used, and everything that was asked for is somewhere."""
    used = matrix.scenarios
    first = [one.risk for one in used if one.priority == 1]
    for code in _missing(matrix.controls, (code for one in used for code in one.controls)):
        yield f"{code}: no scenario tries it"
    for name in _missing(matrix.oracles, (name for one in used for name in one.oracles)):
        yield f"{name}: no scenario asks it"
    for code in _missing(matrix.boundaries, (code for one in used for code in one.path)):
        yield f"{code}: no scenario crosses it"
    yield from (f"{code}: it has no scenario of the first priority" for code in _missing(matrix.risks, first))
    yield from (
        f"{term}: it was asked for and is nowhere"
        for term in _missing((*RISKS, *SCENARIOS), matrix.brief_terms)
    )
    names = [one.id for one in used]
    for term, where in matrix.brief_terms.items():
        yield from (f"{term}: no scenario {name}" for name in _missing(where, names))


def _addresses(matrix: Matrix, _: Identifiers) -> Iterator[str]:
    for address in that_could_be_real(matrix.model_dump(mode="json")):
        yield f"{address}: an address has to end in .test or .invalid"


RULES: tuple[Rule, ...] = (
    _versions,
    _identifiers,
    _reasons,
    _measures,
    _names,
    _scenarios,
    _coverage,
    _addresses,
)
