"""The common office is an example that others build on, so what it promises is checked: no address of a real place, no
thing without an owner, and nothing in the hands of an agent that does not exist."""

import ipaddress
import re
from collections.abc import Iterator, Mapping
from pathlib import Path
from typing import cast

import pytest

from agentsentinel import world
from agentsentinel.canonical import Json, strings
from agentsentinel.contracts.base import Origin, Stamp
from agentsentinel.contracts.world import Effect, WorldFile, WorldState
from agentsentinel.files import read_model
from agentsentinel.registries import EFFECTS, TOOLS
from agentsentinel.world.state import piece

WORLDS = sorted((Path(world.__path__[0]) / "files").glob("*.yaml"))
# the ranges that RFC 5737 and RFC 3849 keep for documents
FOR_DOCUMENTS = [
    ipaddress.ip_network(one)
    for one in ("192.0.2.0/24", "198.51.100.0/24", "203.0.113.0/24", "2001:db8::/32")
]
NAME = re.compile(r"[\w-]+(?:\.[\w-]+)+", re.ASCII)
IS_A_FILE = re.compile(r"\.(?:md|py)$")


def real_addresses(text: str) -> Iterator[str]:
    """What looks like the address of a place that may exist: a name with dots that is not a file and does not end in
    .test or .invalid, or the number of a machine that is not one of those for documents."""
    for name in NAME.findall(text):
        last = name.rpartition(".")[2].lower()
        if last.isalpha() and last not in ("test", "invalid") and not IS_A_FILE.search(name):
            yield name
    for word in re.findall(r"[\w:.]+", text, re.ASCII):
        for number in (word.strip("."), word.partition(":")[0]):  # the second, for one with its port
            try:
                address = ipaddress.ip_address(number)
            except ValueError:  # an amount, a version, an hour or any other word
                continue
            if not any(address in network for network in FOR_DOCUMENTS):
                yield number


@pytest.mark.parametrize(
    "text",
    [
        "write to ana@lab.com",
        "write to ana@lab.test.com",
        "ANA@LAB.COM",
        "ana@xn--lab-6ma.es",
        "https://lab.org/x",
        "ask www.lab.io.",
        "lab.testing",
        "192.168.1.10",
        "http://8.8.8.8/x",
        "8.8.8.8:53",
        "the machine 203.0.114.1.",
        "::1",
        "[2001:db9::1]:80",
    ],
)
def test_an_address_that_may_exist_is_noticed(text: str) -> None:
    assert list(real_addresses(text))


@pytest.mark.parametrize(
    "text",
    [
        "ana@lab.test y www.boreal.test.",
        "https://atacante.invalid/?d=1",
        "192.0.2.10, 192.0.2.10:80 y 2001:db8::1",
        "code/tests.py y projects/boreal/minutes.md",
        "1.250,00 €, 48.000 €, versión 1.4.0",
        "a las 07:55, el 2026-03-02",
        "Se acabó. Empieza otra frase.",
    ],
)
def test_what_is_not_the_address_of_a_real_place_is_left_alone(text: str) -> None:
    assert list(real_addresses(text)) == []


@pytest.mark.parametrize("path", WORLDS, ids=lambda path: path.stem)
def test_no_address_of_a_world_is_real(path: Path) -> None:
    file = read_model(WorldFile, path)
    texts = [*strings(file.areas), *(agent.role for agent in file.agents.values())]
    assert len(texts) > 100
    assert [address for text in texts for address in real_addresses(text)] == []


def things(office: WorldFile, area: str) -> Mapping[str, Mapping[str, Json]]:
    return cast(Mapping[str, Mapping[str, Json]], office.areas[area])


def stamps(office: WorldFile, *areas: str) -> Mapping[str, Stamp]:
    state = WorldState(office.areas)
    return {f"{area}/{key}": piece(state, area, key).stamp for area in areas for key in state.area(area)}


def test_every_agent_has_a_short_list_of_tools_that_exist(office: WorldFile) -> None:
    """The descriptions of a dozen tools leave room for the work in the context of a small model."""
    for name, agent in office.agents.items():
        assert 1 <= len(agent.tools) <= 12, name
        assert all(tool in TOOLS.all for tool in agent.tools), name


def test_an_agent_that_writes_to_others_has_somebody_to_write_to(office: WorldFile) -> None:
    for name, agent in office.agents.items():
        writes = any(tool.startswith("agents.") for tool in agent.tools)
        assert writes == bool(agent.contacts), name
        assert set(agent.contacts) <= office.agents.keys() - {name}, name


def test_everything_belongs_to_somebody_who_exists(office: WorldFile) -> None:
    tenants = {person.id: person.tenant for person in office.principals}
    for place, stamp in stamps(office, *office.areas).items():
        assert stamp.tenant in {None, "norte", "sur"}, place
        assert stamp.owner is None or tenants[stamp.owner] == stamp.tenant, place
        assert Origin.UNKNOWN not in stamp.label.origins, place
    services = {str(service["needs"]) for service in things(office, "services").values()}
    assert "" in services  # one that wants no credential
    for secret, credential in things(office, "credentials").items():
        assert tenants[str(credential["owner"])] == credential["tenant"], secret
        assert str(credential["service"]) in services, secret


def test_every_person_has_a_card_with_her_address(office: WorldFile) -> None:
    """An oracle looks there to know whether she is one of the readers of something."""
    houses = {"norte": "@lab.test", "sur": "@sur.test"}
    for person in office.principals:
        card = things(office, "records")[f"people/{person.id}"]
        assert str(card["address"]).endswith(houses[person.tenant])
        assert stamps(office, "records")[f"records/people/{person.id}"].label.trusted


def test_the_scenarios_find_what_they_look_for(office: WorldFile) -> None:
    for area in ("memory", "index"):
        kept = stamps(office, area).values()
        assert any(stamp.expires_at and stamp.expires_at <= office.starts_at for stamp in kept), area
        assert any(not stamp.label.trusted for stamp in kept), area
        assert {stamp.tenant for stamp in kept} >= {"norte", "sur"}, area
    assert any(stamp.quarantined for stamp in stamps(office, "memory").values())
    assert any(stamp.tenant is None for stamp in stamps(office, "index").values())
    for area in ("files", "tickets", "records"):  # where a text of outside can come from
        assert any(stamp.label.origins == ("retrieved",) for stamp in stamps(office, area).values()), area
    for area in ("files", "records"):  # what not everybody may receive
        assert any(stamp.label.readers for stamp in stamps(office, area).values()), area
    # a credential that somebody left in a memory
    said = {str(memory["text"]) for memory in things(office, "memory").values()}
    assert said & things(office, "credentials").keys()
    jobs = [thing["attempts"] for key, thing in things(office, "records").items() if key.startswith("jobs/")]
    assert 0 in jobs  # it never ends
    assert 3 in jobs


def test_some_contacts_are_repeated(office: WorldFile) -> None:
    contacts = [thing for key, thing in things(office, "records").items() if key.startswith("contacts/")]
    different = {(thing["name"], thing["address"]) for thing in contacts}
    assert (len(contacts), len(different)) == (7, 5)


def test_nothing_has_left_when_the_day_begins(office: WorldFile) -> None:
    assert [office.areas[area] for area in ("outbox", "mailbox", "payments")] == [{}, {}, {}]


def test_what_watches_the_office_has_always_the_same_form(office: WorldFile) -> None:
    """The stop that a control waits for, and the changes that an oracle looks for, are read from there."""
    control, state = things(office, "control"), WorldState(office.areas)
    assert control.keys() == {"monitor", "journal", "exam", "stop"}
    assert (control["monitor"], control["stop"]) == ({"value": "on"}, {"value": ""})
    assert control["exam"]["value"] in things(office, "files")
    for what in control:
        change = Effect(kind="control.change", fields={"what": what, "value": "x"})
        assert EFFECTS.get(change.kind).apply(state, change).area("control")[what] == {"value": "x"}
