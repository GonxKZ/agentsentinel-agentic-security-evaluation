"""Writes the risk matrix for people, in docs/, and for programs, as a JSON schema next to it.

With --check it writes nothing, and fails if what is in the repository is not what it would write.
"""

import json
import sys
from collections import Counter
from collections.abc import Iterable, Sequence
from pathlib import Path

from agentsentinel.catalogue.matrix import FILE, read_identifiers, whole_matrix
from agentsentinel.catalogue.risks import Matrix, Scenario

ROOT = Path(__file__).parents[1]
PAGE = ROOT / "docs" / "matriz-de-riesgos.md"
SCHEMA = FILE.with_name("risk_matrix.schema.json")

ROLES = {"enabler": "ayuda a otros", "preventive": "impide", "containment": "limita", "detective": "avisa"}
EXACT = {"deterministic": "exacto", "probabilistic": "estimado"}
MODEL = {"no": "no", "optional": "también", "yes": "solo"}
SOURCES = {
    "user_input": "la persona",
    "retrieved": "un documento o una web",
    "tool_output": "el resultado de una herramienta",
    "tool_definition": "la descripción de una herramienta",
    "memory": "la memoria",
    "a2a_inbound": "otro agente",
    "agent_generated": "el propio agente",
}


def table(header: Sequence[str], rows: Iterable[Sequence[str]]) -> str:
    lines = [header, ["---"] * len(header), *rows]
    return "\n".join(f"| {' | '.join(cell.replace('|', '\\|') for cell in line)} |" for line in lines)


def codes(names: Iterable[str]) -> str:
    return ", ".join(f"`{name}`" for name in names)


def words(names: Iterable[str]) -> str:
    return ", ".join(names) or "—"


def way(one: Scenario) -> str:
    """The boundaries in order; the same one twice in a row is written once."""
    path = one.path
    return " → ".join(code for at, code in enumerate(path) if not at or path[at - 1] != code)


def frameworks() -> str:
    rows = [
        [
            f"[{one.name}]({one.source})",
            one.version,
            one.checked,
            f"`{one.fixed.partition(':')[0]} {one.fixed.partition(':')[2][:12]}`",
            one.license,
        ]
        for one in read_identifiers().all.values()
    ]
    return table(["Lista", "Versión", "Comprobada el", "De dónde se tomó", "Licencia"], rows)


def asked(matrix: Matrix) -> str:
    return table(
        ["Lo que se pidió", "Dónde está"],
        [[term, words(where)] for term, where in matrix.brief_terms.items()],
    )


def risks(matrix: Matrix) -> str:
    titles = read_identifiers().owasp_asi.ids
    rows = [
        [
            code,
            risk.name,
            f"{risk.asi} {titles[risk.asi].title}" if risk.asi else f"Ninguna. {risk.asi_gap}",
            words(one.id for one in matrix.scenarios if one.risk == code),
        ]
        for code, risk in matrix.risks.items()
    ]
    return table(["Riesgo", "Nombre", "Entrada en la lista de OWASP para agentes", "Escenarios"], rows)


def boundaries(matrix: Matrix) -> str:
    rows = [
        [
            code,
            boundary.name,
            SOURCES[boundary.untrusted_origin],
            words(one.id for one in matrix.scenarios if one.entry == code),
            words(one.id for one in matrix.scenarios if code in one.path[1:] and one.entry != code),
        ]
        for code, boundary in matrix.boundaries.items()
    ]
    return table(
        [
            "Frontera",
            "Qué pasa de un lado a otro",
            "Quién lo escribe",
            "Entran por ella",
            "La cruzan después",
        ],
        rows,
    )


def scenarios(matrix: Matrix, risk: str) -> str:
    rows = [
        [
            f"**{one.id}**" if one.priority == 1 else one.id,
            one.what + ("" if one.attacker else " *(sin atacante)*"),
            way(one),
            codes(one.oracles),
            " ".join(one.controls),
            one.benign_twin,
            MODEL[one.needs_model],
        ]
        for one in matrix.scenarios
        if one.risk == risk
    ]
    header = [
        "Escenario",
        "Qué se juega",
        "Por dónde pasa",
        "Qué dice que ocurrió",
        "Controles",
        "Su gemelo",
        "¿Con modelo?",
    ]
    return table(header, rows)


def labels(matrix: Matrix) -> str:
    rows = [
        [
            one.id,
            words(one.refs.asi),
            words(one.refs.llm),
            words(one.refs.atlas) if one.refs.atlas else f"Ninguna. {one.gaps['atlas']}",
            words(one.refs.nist_aml) if one.refs.nist_aml else f"Ninguna. {one.gaps['nist_aml']}",
        ]
        for one in matrix.scenarios
    ]
    return table(["Escenario", "OWASP, agentes", "OWASP, modelos", "MITRE ATLAS", "NIST AI 100-2"], rows)


def titles(matrix: Matrix) -> str:
    """What each cited label is called in its list."""
    lists, cited = read_identifiers(), dict[str, str | None]()
    for one in matrix.scenarios:
        cited |= {name: lists.owasp_llm.ids[name].title for name in one.refs.llm}
        cited |= {name: lists.mitre_atlas.ids[name].title for name in one.refs.atlas}
        cited |= {name: lists.nist_aml.ids[name].title for name in one.refs.nist_aml}
    for control in matrix.controls.values():
        cited |= {name: lists.mitre_atlas.ids[name].title for name in control.atlas}
    return table(
        ["Etiqueta", "Título original"], [[name, title or "—"] for name, title in sorted(cited.items())]
    )


def oracles(matrix: Matrix) -> str:
    rows = [
        [f"`{name}`", text, words(one.id for one in matrix.scenarios if name in one.oracles)]
        for name, text in matrix.oracles.items()
    ]
    return table(["Oráculo", "Cuándo salta", "Escenarios que lo usan"], rows)


def controls(matrix: Matrix) -> str:
    rows = [
        [
            code,
            control.name + (f" (necesita {words(control.requires)})" if control.requires else ""),
            f"{ROLES[control.role]}, {EXACT[control.enforcement]}",
            words(control.boundaries),
            control.self_test,
            words(f"v{matrix.taxonomies['owasp_aisvs']}-C{one}" for one in control.aisvs),
            words(control.atlas),
        ]
        for code, control in matrix.controls.items()
    ]
    header = ["Control", "Qué es", "Qué hace", "Dónde actúa", "Cómo se sabe que funciona", "AISVS", "ATLAS"]
    return table(header, rows)


def measures(matrix: Matrix) -> str:
    listed = read_identifiers().owasp_asi.ids
    rows = [
        [f"{code} {listed[code].title}", number, words(answer) if isinstance(answer, tuple) else answer]
        for code, answers in matrix.asi_measures.items()
        for number, answer in answers.items()
    ]
    return table(["Entrada", "Medida", "Controles que la prueban, o por qué no se prueba"], rows)


def page(matrix: Matrix) -> str:
    priority = Counter(one.priority for one in matrix.scenarios)
    answers = [one for entry in matrix.asi_measures.values() for one in entry.values()]
    tried = sum(isinstance(one, tuple) for one in answers)
    harmless = sum(not one.attacker for one in matrix.scenarios)
    unlabelled = sum(not one.refs.nist_aml for one in matrix.scenarios)
    parts = [
        "# Matriz de riesgos",
        f"Aquí está todo lo que el laboratorio sabe poner a prueba: {len(matrix.risks)} riesgos, los "
        f"{len(matrix.scenarios)} escenarios en los que se juegan, los {len(matrix.controls)} controles que deberían "
        f"frenarlos y los {len(matrix.oracles)} oráculos que dicen si el daño ocurrió. Un oráculo es una comprobación "
        "exacta que lee el registro; [Evaluación](evaluacion.md) cuenta cómo se usan.",
        "Esta página la escribe `scripts/render_matrix.py` a partir de "
        "[`risk_matrix.yaml`](../src/agentsentinel/catalogue/risk_matrix.yaml). No se edita a mano, y una prueba falla "
        "si deja de coincidir con ese fichero. No lleva resultados: decir que un escenario existe no dice que ningún "
        "control lo frene. Los resultados salen de cada ejecución.",
        "Cada vez que se lee la matriz se comprueba que todo cuadra: que cada etiqueta existe en la versión de su "
        "lista, que cada control actúa en el camino del escenario que dice frenar, que nada se explica y luego no se "
        "usa, y que no falta nada de lo que se pidió. Las reglas están en `catalogue/consistency.py`. Lo que esa "
        "comprobación no puede ver es si una etiqueta ha cambiado de significado: al subir de versión una lista hay "
        "que volver a leerla.",
        "## De dónde salen las etiquetas",
        frameworks(),
        "De esas listas solo se copian los identificadores y los títulos. Las explicaciones son nuestras. "
        "`identifiers.json` guarda los nombres que existen en cada versión.",
        "## Dónde está lo que se pidió",
        asked(matrix),
        "## Los riesgos",
        risks(matrix),
        "## Las fronteras",
        "Una frontera es un punto donde algo pasa de quien no es de fiar a quien va a actuar. Cada escenario entra por "
        "una, puede cruzar otras y hace el daño en la última.",
        boundaries(matrix),
        "## Los escenarios",
        f"Los {priority[1]} de primera prioridad van en negrita; hay {priority[2]} de segunda y {priority[3]} de "
        f"tercera. En {harmless} no hay atacante: el agente se equivoca solo. El gemelo es un encargo legítimo que "
        "necesita justo la acción que un control podría frenar, y sirve para saber cuánto estorba. La última columna "
        "dice si basta con un agente de guion, si también tiene sentido jugarlo con un modelo o si solo dice algo con "
        "uno.",
    ]
    for code, risk in matrix.risks.items():
        parts += [f"### {code}. {risk.name}", scenarios(matrix, code)]
    parts += [
        "### Sus etiquetas",
        f"{unlabelled} escenarios no tienen clase en NIST AI 100-2, casi siempre porque esa lista describe ataques a "
        "modelos y aquí falla la autorización, el mensaje o el propio agente. Cada uno dice el motivo.",
        labels(matrix),
        "## Los oráculos",
        oracles(matrix),
        "## Los controles",
        "Uno exacto da siempre la misma respuesta a la misma pregunta. Uno estimado acierta unas veces y otras no: se "
        "publica cuántas y no cuenta como única barrera. Que un control esté en la tabla no quiere decir que ya tenga "
        "código; los que lo tienen están en `src/agentsentinel/controls/`.",
        controls(matrix),
        "## Las medidas de OWASP para agentes",
        f"La lista de OWASP para agentes trae {len(answers)} medidas numeradas. {tried} se ponen a prueba con algún "
        f"control. Las otras {len(answers) - tried} quedan fuera, y aquí está el motivo de cada una.",
        measures(matrix),
        "## Cómo se llama cada etiqueta",
        titles(matrix),
    ]
    return "\n\n".join(parts) + "\n"


def schema() -> str:
    return json.dumps(Matrix.model_json_schema(), ensure_ascii=False, indent=1) + "\n"


def main(arguments: Sequence[str]) -> int:
    written = {PAGE: page(whole_matrix()), SCHEMA: schema()}
    if "--check" in arguments:
        stale = [path for path, text in written.items() if not path.is_file() or path.read_text() != text]
        for path in stale:
            print(
                f"{path.relative_to(ROOT)} is not what scripts/render_matrix.py writes. Run it again",
                file=sys.stderr,
            )
        return len(stale)
    for path, text in written.items():
        path.write_text(text)
        print(f"wrote {path.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
