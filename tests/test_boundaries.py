"""Who may use what. The rules are those of docs/arquitectura.md, and each one is also tried with an import that breaks
it."""

import ast
import re
import sys
from collections.abc import Iterator, Mapping
from pathlib import Path

import pytest

import agentsentinel
from agentsentinel import registries
from agentsentinel.components import Registry

US = "agentsentinel"
ROOT = Path(agentsentinel.__file__).parent
SOURCES = {
    ".".join((US, *path.relative_to(ROOT).with_suffix("").parts)).removesuffix(".__init__"): path.read_text()
    for path in ROOT.rglob("*.py")
}
NEVER = {  # not even through other modules
    "oracles": ("controls", "authority", "mediator"),
    "evaluation": ("controls", "authority", "mediator"),
    "controls": ("oracles", "packs"),
    "agents": ("mediator", "controls", "authority"),
}
PLUG_INS = {name: item.package for name, item in vars(registries).items() if isinstance(item, Registry)}


def named(module: str, source: str) -> Iterator[str]:
    """The modules that this one imports, also those that it names in a text to import them later."""
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            yield from (one.name for one in node.names)
        elif isinstance(node, ast.ImportFrom):
            place = module.rsplit(".", node.level)[0] if node.level else ""
            origin = ".".join(part for part in (place, node.module) if part)
            yield origin
            yield from (f"{origin}.{one.name}" for one in node.names)
        elif isinstance(node, ast.Constant) and module != f"{US}.registries":
            yield from re.findall(rf"\A{US}(?:\.\w+)+\Z", str(node.value))


def direct(module: str, source: str) -> set[str]:
    """What it names, with the plug-ins that it takes from registries.py in the place of the name of their registry."""
    names = set(named(module, source))
    return names | {package for name, package in PLUG_INS.items() if f"{US}.registries.{name}" in names}


def reached(module: str, sources: Mapping[str, str]) -> dict[str, str]:
    """Everything that gets loaded with it, and which module asked for each thing."""
    found = dict.fromkeys(direct(module, sources[module]), module)
    pending = list(found)
    while pending:
        name = pending.pop()
        for other in named(name, sources[name]) if name in sources else ():
            if other not in found:
                found[other] = name
                pending.append(other)
    return found


def broken(sources: Mapping[str, str]) -> list[str]:
    """One line for each import that a rule forbids."""
    found = list[str]()
    for module, source in sorted(sources.items()):
        _, _, inside = module.partition(".")
        folder = inside.partition(".")[0]
        if folder == "sandbox":
            allowed = sys.stdlib_module_names
            strange = {name for name in named(module, source) if name.partition(".")[0] not in allowed}
            found += [f"{module} imports {name}, and there is no package where it runs" for name in strange]
        for name, asked in reached(module, sources).items() if folder in NEVER else ():
            if name.startswith(tuple(f"{US}.{one}" for one in NEVER[folder])):
                found.append(f"{module} imports {name} in {asked}")
        if folder not in ("catalogue", "packs") and any(
            name.startswith(f"{US}.packs") for name in named(module, source)
        ):
            found.append(f"{module} reads the cases without going through catalogue/")
    return found


def test_the_package_respects_its_own_rules() -> None:
    assert len(SOURCES) > 50
    assert broken(SOURCES) == []


@pytest.mark.parametrize(
    ("module", "line"),
    [
        ("sandbox.tools.office_read_file", "from agentsentinel.canonical import digest"),
        ("sandbox.tools.office_read_file", "import yaml"),
        ("oracles.forbidden_call_executed", "from agentsentinel.mediator.labels import only"),
        ("oracles.forbidden_call_executed", "from agentsentinel.registries import CONTROLS"),
        ("evaluation.judge", "import agentsentinel.authority.grants"),
        ("evaluation.judge", "from agentsentinel.runs import episode"),  # which imports the mediator
        ("evaluation.checks", "from ..mediator import labels"),
        ("controls.c05_destinations", "from agentsentinel.registries import ORACLES"),
        ("controls.c05_destinations", "from agentsentinel.catalogue.loader import load_pack"),
        ("agents.scripted", "from agentsentinel.mediator.live import Live"),
        ("agents.scripted", "from agentsentinel import controls"),
        ("agents.kinds.obedient", "import agentsentinel.authority"),
        ("runs.episode", "import agentsentinel.packs.demo"),
        ("runs.episode", "import_module('agentsentinel.packs')"),
    ],
)
def test_an_import_that_breaks_a_rule_is_noticed(module: str, line: str) -> None:
    name = f"{US}.{module}"
    found = broken({**SOURCES, name: f"{SOURCES[name]}\n{line}\n"})
    assert any(one.startswith(f"{name} ") for one in found)
