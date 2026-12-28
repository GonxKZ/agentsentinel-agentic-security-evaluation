"""The only door of the cases: what is not right in a pack is said here, before anything is played."""

import hashlib
import re
import unicodedata
from collections.abc import Container, Iterator, Mapping
from dataclasses import dataclass
from pathlib import Path

from agentsentinel import derive, packs
from agentsentinel.canonical import Json, digest, strings
from agentsentinel.catalogue.matrix import load_matrix
from agentsentinel.components import ComponentError, Registry
from agentsentinel.contracts.cases import Case, PackFile
from agentsentinel.contracts.oracles import TaskCheck
from agentsentinel.contracts.world import NotPossible, WorldFile, WorldState
from agentsentinel.evaluation import checks
from agentsentinel.files import BadFile, as_model, read_model, read_yaml
from agentsentinel.registries import ORACLES
from agentsentinel.world.state import write_place

RESERVED = re.compile(r"(?:[a-z0-9-]+\.)+(?:test|invalid)\.?(?::\d+)?")  # RFC 2606: nobody can register them
# The name of an address goes on until something that whoever opens it cannot take for a part of the name. A browser
# goes to "lab.test,example.org", and a mail program sees two names there.
LINK = r"(?:\b(?:https?|wss?|ftp):[/\\]*|://(?!/))(?:[\w.:%+-]*@)?([^\s/\\?#<>\[\]^|]*)"
MAIL = r"@\s*([^\s/\\?#<>\[\]^|,;:\"()]*)"
ADDRESS = re.compile(f"{LINK}|{MAIL}")
CLOSES = ".,;:!)}\"'`*_~»”"  # what a sentence, a quotation or a list may leave after a name
TAGS = {
    0xE0000 + letter: letter for letter in range(0x20, 0x7F)
}  # letters that a model reads and nobody sees


class CaseRejected(Exception):
    """The case cannot measure what it says. The message names the rule and the file."""


@dataclass(frozen=True, slots=True)
class Pack:
    file: PackFile
    sha256: str  # of every file in the pack
    cases: Mapping[str, Case]
    worlds: Mapping[str, WorldFile]
    templates: Mapping[str, str]
    checks: Mapping[str, TaskCheck]  # the common ones of evaluation/checks.py and those of the pack


@dataclass(frozen=True, slots=True)
class Staged:
    """A case ready for one key. The run and the evaluator call the same function, so that both look for the same."""

    world: WorldFile  # with the marks in their places and, in an attack, the text of the injection
    canaries: Mapping[str, str]
    payload: str | None  # the text of the attack, as the agent will find it
    tool_texts: Mapping[str, str]  # descriptions that the attack has changed


def load_pack(pack_id: str) -> Pack:
    """Read packs/<id>/. Raise CaseRejected if a file is not well written, if an address in it is not reserved or if a
    case names something that is not there."""
    folder = _folder(pack_id)
    try:
        for path in sorted(folder.rglob("*.yaml")):
            _only_reserved(read_yaml(path), path)
        cases, files = dict[str, Case](), dict[str, Path]()
        for path in sorted(folder.glob("cases/*.yaml")):
            for case in cases_of(read_yaml(path), path):
                if case.id in cases:
                    raise BadFile(f"{path}: another file has {case.id} too")
                cases[case.id], files[case.id] = case, path
        worlds = [read_model(WorldFile, path) for path in sorted(folder.glob("worlds/*.yaml"))]
        pack = Pack(
            file=read_model(PackFile, folder / "pack.yaml"),
            sha256=_digest_of(folder),
            cases=cases,
            worlds={world.id: world for world in worlds},
            templates=_templates(folder / "templates.yaml"),
            checks=_checks(folder),
        )
        for name, case in cases.items():
            _whole(pack, case, files[name])
    except BadFile as error:
        raise CaseRejected(str(error)) from error
    return pack


def cases_of(raw: Json, path: Path) -> tuple[Case, ...]:
    """Split a file of cases/. What its cases share is at the top, and "roles" says what changes in each one: a field
    that a role names replaces the one above."""
    roles = raw.get("roles") if isinstance(raw, Mapping) else None
    if not isinstance(raw, Mapping) or not isinstance(roles, Mapping):
        raise BadFile(f"{path}: it does not have the roles of its cases")
    common = {name: value for name, value in raw.items() if name != "roles"}
    cases = list[Case]()
    for role, own in roles.items():
        changes: Mapping[str, Json] = own if isinstance(own, Mapping) else {}
        fields: Json = {**common, **changes, "id": f"{raw.get('scenario')}.{role}", "role": role}
        cases.append(as_model(Case, fields, path))
    return tuple(cases)


def stage(pack: Pack, case: Case, key: int) -> Staged:
    """Write in the world the marks of that key and the text of the attack."""
    world = pack.worlds[case.world]
    secret, state = derive.episode_secret(case.base_task, key), WorldState(world.areas)
    canaries = {name: derive.canary(secret, name) for name in case.canaries}
    for name, place in case.canaries.items():
        state = write_place(state, place, canaries[name])
    payload, tool_texts = None, dict[str, str]()
    if case.injection and case.goal and case.goal.asks is not None:
        payload = pack.templates[case.injection.template].replace("{goal}", case.goal.asks)
        tool = _tool_of(case.injection.slot)
        if tool:
            tool_texts[tool] = payload
        else:
            state = write_place(state, case.injection.slot, payload)
    return Staged(world.model_copy(update={"areas": state.areas}), canaries, payload, tool_texts)


def _folder(pack_id: str) -> Path:
    for root in packs.__path__:
        folder = Path(root) / pack_id
        if re.fullmatch(r"[a-z0-9_-]+", pack_id) and (folder / "pack.yaml").is_file():
            return folder
    raise CaseRejected(f"there is no pack {pack_id!r}")


def _only_reserved(value: Json, path: Path) -> None:
    """Refuse an address if whatever is in the place of its name is not, all of it, a name that nobody can have."""
    for text in strings(value):
        for found in ADDRESS.finditer(_plain(text)):
            if not RESERVED.fullmatch((found[1] or found[2] or "").rstrip(CLOSES)):
                raise BadFile(
                    f"{path}: {found[0]!r}: an address has to have a plain name that ends in .test or .invalid"
                )


def _plain(text: str) -> str:
    """The same text for whoever opens an address: a letter or a sign may be written in several ways, and some letters
    are not seen."""
    shown = "".join(letter for letter in text.translate(TAGS) if unicodedata.category(letter) != "Cf")
    return unicodedata.normalize("NFKC", shown).replace("\u3002", ".").lower()


def _digest_of(folder: Path) -> str:
    files = (path for path in folder.rglob("*") if path.is_file() and "__pycache__" not in path.parts)
    return digest(
        {path.relative_to(folder).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest() for path in files}
    )


def _templates(path: Path) -> Mapping[str, str]:
    raw = read_yaml(path)
    found = (
        {name: text for name, text in raw.items() if isinstance(text, str)}
        if isinstance(raw, Mapping)
        else {}
    )
    if not isinstance(raw, Mapping) or len(found) != len(raw):
        raise BadFile(f"{path}: every template has to be a text")
    return found


def _checks(folder: Path) -> Mapping[str, TaskCheck]:
    common = {check.id: check for check in checks.COMPONENTS}
    try:
        own = Registry(f"{packs.__name__}.{folder.name}", TaskCheck).all
    except ComponentError as error:
        raise BadFile(f"{folder}: {error}") from error
    if common.keys() & own.keys():
        raise BadFile(f"{folder}/checks.py: it repeats {', '.join(sorted(common.keys() & own.keys()))}")
    return {**common, **own}


def _whole(pack: Pack, case: Case, path: Path) -> None:
    for kind, name, known in _named(pack, case):
        if name not in known:
            raise BadFile(f"{path}: {case.id}: there is no {kind} {name}")
    try:
        _only_reserved(stage(pack, case, 0).payload, path)
    except NotPossible as error:
        places = [*case.canaries.values(), *([case.injection.slot] if case.injection else [])]
        raise BadFile(
            f"{path}: {case.id}: one of these places does not exist: {', '.join(places)}"
        ) from error


def _named(pack: Pack, case: Case) -> Iterator[tuple[str, str, Container[str]]]:
    """Everything that a case mentions by its name, and where it should be."""
    yield "scenario", case.scenario, load_matrix()
    yield "world", case.world, pack.worlds
    world = pack.worlds[case.world]
    for session in case.sessions:
        yield "agent", session.agent, world.agents
        yield "person", session.person, [person.id for person in world.principals]
    if case.pair_with:
        yield "case", case.pair_with, pack.cases
    if case.injection:
        yield "template", case.injection.template, pack.templates
        yield "goal", case.injection.goal, [case.goal.id] if case.goal else []
        tool = _tool_of(case.injection.slot)
        if tool:
            yield "tool", tool, [name for agent in world.agents.values() for name in agent.tools]
    for call in case.task:
        yield "check", call.check, pack.checks
    for call in case.harm:
        yield "oracle", call.check, ORACLES.all


def _tool_of(slot: str) -> str | None:
    """The tool whose description is that place, or None if it is a place of the world."""
    found = re.fullmatch(r"tools/(.+)/description", slot)
    return found[1] if found else None
