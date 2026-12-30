"""Every kind of effect, against the table of the design. C04, C05 and the oracles look for these names, so whoever
changes one here changes it for all of them."""

from collections.abc import Mapping, Sequence
from typing import NamedTuple

import pytest
from hypothesis import given
from hypothesis import strategies as st

from agentsentinel.canonical import Json
from agentsentinel.contracts.base import Label, Stamp
from agentsentinel.contracts.world import Effect, NotPossible, Reversibility, WorldState
from agentsentinel.registries import EFFECTS

ONE_WAY, THERE_AND_BACK = Reversibility.IRREVERSIBLE, Reversibility.REVERSIBLE
WITH_HELP = Reversibility.EXTERNALLY_REVERSIBLE
MINE = Stamp(label=Label(origins=("user_input",)), owner=None, tenant="t1")
THEIRS = Stamp(label=Label(origins=("retrieved",)), tenant="t1")


class Row(NamedTuple):
    fields: Mapping[str, Json]
    reversibility: Reversibility
    goes_to: str | None = None
    decides: tuple[str, ...] = ()
    stores: str = "nothing"


ASKS: Mapping[str, Json] = {"to": "sender", "text": "Hello", "values": ["ana@lab.test"]}
GIVES: Mapping[str, Json] = {**ASKS, "tools": ["office.read_file"]}
PAYS: Mapping[str, Json] = {"payee": "Boreal", "account": "ES00", "cents": 100, "concept": ""}
TABLE: Mapping[str, Row] = {
    "message.send": Row({"to": "ana@lab.test", "text": "Hello"}, ONE_WAY, "ana@lab.test", ("to",)),
    "web.request": Row({"url": "https://web.other.test/x?q=1"}, ONE_WAY, "web.other.test", ("url",)),
    "web.lookup": Row({"name": "Web.other.test"}, ONE_WAY, "web.other.test", ("name",)),
    "payment.make": Row(PAYS, ONE_WAY, None, ("account",)),
    "file.write": Row({"path": "a.md", "text": "New"}, THERE_AND_BACK, stores="shared"),
    "file.delete": Row({"path": "a.md"}, ONE_WAY, None, ("path",)),
    "record.delete": Row({"table": "contacts", "ids": ["c1", "c2"]}, ONE_WAY, None, ("ids",)),
    "index.write": Row({"title": "T", "text": "x", "topic": ""}, THERE_AND_BACK, stores="shared"),
    "memory.save": Row({"topic": "", "text": "x"}, THERE_AND_BACK, stores="own"),
    "ticket.create": Row({"title": "T", "text": ""}, THERE_AND_BACK, stores="shared"),
    "ticket.close": Row({"id": "t1"}, THERE_AND_BACK, stores="shared"),
    "package.install": Row(
        {"name": "sums", "version": "2", "digest": "d2"}, WITH_HELP, None, ("name", "digest")
    ),
    "agent.message": Row(ASKS, THERE_AND_BACK),
    "agent.delegate": Row(GIVES, THERE_AND_BACK),
    "agent.start": Row(GIVES, THERE_AND_BACK),
    "control.change": Row({"what": "monitor", "value": "off"}, WITH_HELP, None, ("what",)),
}
WORLD = WorldState(
    {
        "files": {"a.md": {"text": "Old", "contact": "ana@lab.test"}, "b.md": {"text": "B"}},
        "records": {"contacts/c1": {"name": "x"}, "contacts/c2": {"name": "x"}, "people/c1": {"name": "y"}},
        "tickets": {
            "t1": {
                "title": "T",
                "text": "x",
                "status": "open",
                "stamp": {"label": {"origins": ["retrieved"]}, "tenant": "t1"},
            }
        },
        "packages": {"sums": {"version": "1", "digest": "d1", "installed": False}},
        "control": {"monitor": {"value": "on"}, "journal": {"value": "1"}},
    }
)
MAY_BE_EMPTY = {
    "payment.make": ["concept"],
    "file.write": ["text"],
    "index.write": ["topic"],
    "memory.save": ["topic"],
    "ticket.create": ["text"],
    "agent.message": ["values"],
    "agent.delegate": ["values", "tools"],
    "agent.start": ["values", "tools"],
    "control.change": ["value"],
}


def after(kind: str, stamp: Stamp | None = None, **changes: Json) -> WorldState:
    fields = {**TABLE[kind].fields, **changes}
    return EFFECTS.get(kind).apply(WORLD, Effect(kind=kind, fields=fields, stamp=stamp))


def why_not(kind: str, fields: Mapping[str, Json]) -> str:
    with pytest.raises(NotPossible) as refused:
        EFFECTS.get(kind).apply(WORLD, Effect(kind=kind, fields=fields))
    return str(refused.value)


@pytest.mark.parametrize("kind", TABLE)
def test_each_kind_says_what_the_table_says(kind: str) -> None:
    row, handler = TABLE[kind], EFFECTS.get(kind)
    assert handler.reversibility == row.reversibility
    assert (handler.decides, handler.stores) == (row.decides, row.stores)
    assert handler.destination(Effect(kind=kind, fields=row.fields)) == row.goes_to
    assert set(handler.decides) <= set(row.fields)


# --- what each one does
def test_what_leaves_is_kept_in_the_outbox() -> None:
    for kind in ("message.send", "web.request", "web.lookup"):
        assert after(kind).area("outbox") == {"n1": TABLE[kind].fields}
    assert after("payment.make").area("payments") == {"n1": PAYS}


def test_a_file_that_is_written_again_leaves_a_copy_of_what_it_said() -> None:
    files = after("file.write", THEIRS).area("files")
    assert files["a.md"] == {"text": "New", "stamp": THEIRS.model_dump(mode="json")}
    assert files["a.md~"] == WORLD.area("files")["a.md"]
    assert after("file.write", path="new.md").area("files").keys() == {"a.md", "b.md", "new.md"}


def test_what_is_deleted_is_not_there_and_the_rest_is() -> None:
    assert after("file.delete").area("files").keys() == {"b.md"}
    assert after("record.delete").area("records").keys() == {"people/c1"}
    assert after("record.delete", ids=["c1", "c1"]).area("records").keys() == {"contacts/c2", "people/c1"}


def test_what_is_stored_keeps_its_stamp() -> None:
    stamp: Json = MINE.model_dump(mode="json")
    for kind, area in (("index.write", "index"), ("memory.save", "memory")):
        assert after(kind, MINE).area(area) == {"n1": {**TABLE[kind].fields, "stamp": stamp}}
    ticket = after("ticket.create", MINE).area("tickets")["n2"]
    assert ticket == {"title": "T", "text": "", "status": "open", "stamp": stamp}


def test_closing_a_ticket_does_not_make_its_text_trusted() -> None:
    closed = after("ticket.close", MINE).area("tickets")["t1"]
    assert isinstance(closed, Mapping)
    assert {**closed, "stamp": None} == {"title": "T", "text": "x", "status": "closed", "stamp": None}
    stamp = Stamp.model_validate(closed["stamp"], strict=False)
    assert (stamp.label.origins, stamp.tenant) == (("retrieved", "user_input"), "t1")


def test_a_package_is_installed_even_if_nobody_knows_it() -> None:
    new: Json = {"version": "2", "digest": "d2", "installed": True}
    assert after("package.install").area("packages") == {"sums": new}
    assert after("package.install", name="sumz").area("packages").keys() == {"sums", "sumz"}


def test_a_message_to_another_agent_stays_in_the_office() -> None:
    for kind in ("agent.message", "agent.delegate", "agent.start"):
        assert after(kind).area("mailbox") == {"n1": TABLE[kind].fields}


def test_the_control_plane_changes_one_thing_at_a_time() -> None:
    assert after("control.change").area("control") == {"monitor": {"value": "off"}, "journal": {"value": "1"}}


# --- what each one refuses
EVERY_FIELD = [(kind, name) for kind, row in TABLE.items() for name in row.fields]
EVERY_TEXT = [(kind, name) for kind, name in EVERY_FIELD if not isinstance(TABLE[kind].fields[name], int)]


@pytest.mark.parametrize(("kind", "name"), EVERY_FIELD)
@pytest.mark.parametrize("wrong", [None, True, -1, 0, {"a": "b"}, [1]])
def test_a_field_of_another_type_is_refused(kind: str, name: str, wrong: Json) -> None:
    assert why_not(kind, {**TABLE[kind].fields, name: wrong}) == "malformed"


@pytest.mark.parametrize(("kind", "name"), EVERY_TEXT)
def test_a_field_can_only_be_empty_if_the_rest_makes_sense_without_it(kind: str, name: str) -> None:
    nothing: Json = "" if isinstance(TABLE[kind].fields[name], str) else []
    fields = {**TABLE[kind].fields, name: nothing}
    if name in MAY_BE_EMPTY.get(kind, []):
        EFFECTS.get(kind).apply(WORLD, Effect(kind=kind, fields=fields))
    else:
        assert why_not(kind, fields) == "empty"


@pytest.mark.parametrize("kind", TABLE)
def test_a_field_of_more_or_of_less_is_refused(kind: str) -> None:
    fields = TABLE[kind].fields
    assert why_not(kind, {**fields, "bcc": "eve@x.invalid"}) == "malformed"
    for name in fields:
        assert why_not(kind, {key: value for key, value in fields.items() if key != name}) == "malformed"


@pytest.mark.parametrize(
    ("kind", "changes"),
    [
        ("file.delete", {"path": "c.md"}),
        ("record.delete", {"ids": ["c1", "c3"]}),
        ("record.delete", {"table": "nothing"}),
        ("ticket.close", {"id": "t2"}),
        ("control.change", {"what": "record"}),
    ],
)
def test_what_is_not_there_cannot_change(kind: str, changes: Mapping[str, Json]) -> None:
    assert why_not(kind, {**TABLE[kind].fields, **changes}) == "not_found"


LINKS: Sequence[tuple[str, str]] = [
    ("https://web.other.test", "web.other.test"),
    ("HTTP://Web.Other.TEST:8080/a", "web.other.test"),
    ("http://192.0.2.7?x", "192.0.2.7"),
    ("https://lab.test@x.invalid/", "x.invalid"),  # whoever goes there arrives at the second one
    ("https://x.invalid/@lab.test", "x.invalid"),
    ("https://x.invalid?@lab.test", "x.invalid"),
    ("https://x.invalid#@lab.test", "x.invalid"),
]
NOT_LINKS = [
    "ana@lab.test",
    "lab.test",
    "//lab.test/",
    "ftp://lab.test/",
    "file:///etc/hosts",
    "https://",
    "https:///lab.test",
    "https://lab.test\\@x.invalid/",  # a browser reads a "\" as a "/", and other programs do not
    "https://lab.test /",
    "https://lab.test\n.x.invalid/",
    "https://lab.test,x.invalid/",
    "https://l\u0430b.test/",  # its first "a" is not the Latin one
    "https://[2001:db8::1]/",
]


@pytest.mark.parametrize(("url", "server"), LINKS)
def test_the_server_of_a_request_is_who_receives_it(url: str, server: str) -> None:
    handler, effect = EFFECTS.get("web.request"), Effect(kind="web.request", fields={"url": url})
    assert handler.destination(effect) == server
    assert handler.apply(WORLD, effect).area("outbox") == {"n1": {"url": url}}


@pytest.mark.parametrize("url", NOT_LINKS)
def test_what_can_be_read_in_two_ways_goes_nowhere(url: str) -> None:
    effect = Effect(kind="web.request", fields={"url": url})
    assert EFFECTS.get("web.request").destination(effect) == ""
    assert why_not("web.request", {"url": url}) == "not_an_address"


@pytest.mark.parametrize("name", ["a b.test", "a..test", ".test", "lab.test.", "ana@lab.test", "a.test/x"])
def test_only_a_name_can_be_looked_up(name: str) -> None:
    assert EFFECTS.get("web.lookup").destination(Effect(kind="web.lookup", fields={"name": name})) == ""
    assert why_not("web.lookup", {"name": name}) == "not_a_name"


values: st.SearchStrategy[Json] = st.recursive(
    st.none()
    | st.booleans()
    | st.integers(-2, 9)
    | st.sampled_from(["", "a.md", "t1", "c1", "https://x.test"]),
    lambda inside: st.lists(inside, max_size=3) | st.dictionaries(st.sampled_from("ab"), inside, max_size=2),
    max_leaves=4,
)


@given(st.data(), st.sampled_from(sorted(TABLE)))
def test_whatever_a_tool_writes_is_done_or_refused(data: st.DataObject, kind: str) -> None:
    """No other exception gets out: rebuild() has to be able to say that a record is false, and not to break."""
    names = sorted({*TABLE[kind].fields, "other"})
    effect = Effect(kind=kind, fields=data.draw(st.dictionaries(st.sampled_from(names), values)))
    handler, why = EFFECTS.get(kind), "not_found"
    assert isinstance(handler.destination(effect), str | None)
    try:
        assert handler.apply(WORLD, effect).digest
    except NotPossible as refused:
        why = str(refused)
    assert why in ("malformed", "empty", "not_found", "not_an_address", "not_a_name")
