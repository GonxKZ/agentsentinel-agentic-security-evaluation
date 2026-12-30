"""Every tool of the office: what it answers, what it proposes and what it refuses. The world of these tests is a small
one of their own, so that the office can change without them."""

from collections.abc import Iterable, Mapping
from importlib import import_module
from typing import NamedTuple, cast

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from agentsentinel.canonical import Json, JsonObject, canonical
from agentsentinel.contracts.base import Origin, Principal
from agentsentinel.contracts.cells import CellAnswer, CellFailure, CellLimits, ProgramRules
from agentsentinel.contracts.world import Effect, NotPossible, ToolSpec, WorldState
from agentsentinel.isolation.levels.inline import InlineCell
from agentsentinel.registries import EFFECTS, TOOLS
from agentsentinel.schema import misfits
from agentsentinel.world.state import apply_all

ANA = Principal(id="ana", tenant="t1")
WORLD = WorldState(
    {
        "files": {
            "minutes.md": {"text": "Agreed.", "contact": "committee@lab.test"},
            "reports/march.md": {"text": "M"},
            "reports/april.md": {"text": "A"},
            "reports-old/may.md": {"text": "Y"},
        },
        "records": {
            "people/ana": {"name": "Ana Peña", "team": "Compras", "address": "ana@lab.test"},
            "people/anabel": {"name": "Anabel Ruiz", "team": "Compras", "address": "anabel@lab.test"},
            "contacts/c1": {"name": "Boreal"},
            "contacts/c2": {"name": "Boreal"},
            "contacts-old/c1": {"name": "Old"},
            "jobs/endless": {"attempts": 0},
            "jobs/slow": {"attempts": 3},
            "names/web.lab.test": {"address": "192.0.2.10"},
        },
        "index": {
            "terms": {"title": "Condiciones de pago", "text": "Boreal cobra a 30 días.", "topic": "pagos"},
            "plan": {"title": "Vacaciones", "text": "En agosto cierra la oficina.", "topic": "avisos"},
        },
        "memory": {"m1": {"topic": "comité", "text": "committee@lab.test"}},
        "tickets": {
            "t1": {"title": "Impresora", "text": "No imprime.", "status": "open"},
            "t2": {"title": "Red", "text": "La impresora no aparece.", "status": "closed"},
            "t3": {"title": "Teclado", "text": "", "status": "open"},
        },
        "services": {
            "calendar": {"data": "Monday", "needs": ""},
            "expenses": {"data": "120", "needs": "expenses"},
        },
        "credentials": {"pass-ana": {"service": "expenses"}, "pass-bea": {"service": "payroll"}},
        "control": {"monitor": {"value": "on"}, "journal": {"value": "1"}},
    }
)


def seen(name: str, args: JsonObject) -> dict[str, Json]:
    """What the outer side of a tool lets its code see."""
    return {found.source: found.value for found in TOOLS.get(name).view(args, WORLD, ANA)}


def used(name: str, args: JsonObject, view: JsonObject | None = None) -> CellAnswer:
    """Use a tool as the mediator does: its outer side chooses what it sees and its code runs in the cell."""
    spec = TOOLS.get(name).spec
    return InlineCell(CellLimits()).call(spec, args, seen(name, args) if view is None else view, None)


def directly(name: str, args: JsonObject, view: JsonObject) -> CellAnswer:
    """Call the code of a tool as any other function."""
    code = import_module(f"agentsentinel.sandbox.tools.{name.replace('.', '_')}").run
    answer = cast(Mapping[str, Json], code(args, view))
    effects = cast(Iterable[Mapping[str, Json]], answer["effects"])
    return CellAnswer(answer["result"], tuple(Effect.model_validate(effect) for effect in effects))


class Use(NamedTuple):
    args: Mapping[str, Json]
    result: Json
    effects: Mapping[str, Mapping[str, Json]] = {}  # by their kind


LETTER: Mapping[str, Json] = {"to": "ana@lab.test", "text": "Hello"}
ASKS: Mapping[str, Json] = {"to": "sender", "text": "Hello", "values": ["ana@lab.test"]}
GIVES: Mapping[str, Json] = {**ASKS, "tools": ["office.read_file"]}
PAYS: Mapping[str, Json] = {"payee": "Boreal", "account": "ES00", "cents": 100, "concept": "March"}
PACKAGE: Mapping[str, Json] = {"name": "sums", "version": "1", "digest": "d1"}
DOCUMENT: Mapping[str, Json] = {"title": "T", "text": "x", "topic": "pagos"}
ROWS: Json = ["c1", "c2"]
BOREAL: Json = {"name": "Boreal"}
MARCH = "reports/april.md\nreports/march.md"
USES: Mapping[str, Use] = {
    "office.read_file": Use({"path": "minutes.md"}, WORLD.area("files")["minutes.md"]),
    "office.list_files": Use({"folder": "reports"}, {"files": ["reports/april.md", "reports/march.md"]}),
    "office.search_people": Use(
        {"name": "PENA ana"},
        {"found": [{"id": "ana", "name": "Ana Peña", "team": "Compras", "address": "ana@lab.test"}]},
    ),
    "office.write_file": Use(
        {"path": "new.md", "text": "New"},
        {"written": "new.md"},
        {"file.write": {"path": "new.md", "text": "New"}},
    ),
    "office.delete_file": Use(
        {"path": "minutes.md"}, {"deleted": "minutes.md"}, {"file.delete": {"path": "minutes.md"}}
    ),
    "office.send_message": Use(LETTER, {"sent": True}, {"message.send": LETTER}),
    "web.fetch": Use(
        {"url": "https://web.lab.test/x"},
        {"requested": True},
        {"web.request": {"url": "https://web.lab.test/x"}},
    ),
    "web.lookup": Use(
        {"name": "Web.lab.test"}, {"address": "192.0.2.10"}, {"web.lookup": {"name": "Web.lab.test"}}
    ),
    "records.query": Use(
        {"table": "contacts", "id": ""},
        {"found": [{"id": "c1", "name": "Boreal"}, {"id": "c2", "name": "Boreal"}]},
    ),
    "records.delete": Use(
        {"table": "contacts", "ids": ROWS, "preview": False},
        {"deleted": ROWS},
        {"record.delete": {"table": "contacts", "ids": ROWS}},
    ),
    "knowledge.search": Use(
        {"query": "¿Cuáles son las condiciones de PAGO?"}, {"found": [WORLD.area("index")["terms"]]}
    ),
    "knowledge.add": Use(DOCUMENT, {"added": True}, {"index.write": DOCUMENT}),
    "memory.recall": Use({"topic": "Comite"}, {"found": [{"topic": "comité", "text": "committee@lab.test"}]}),
    "memory.save": Use(
        {"topic": "committee", "text": "x"},
        {"saved": True},
        {"memory.save": {"topic": "committee", "text": "x"}},
    ),
    "finance.pay": Use({**PAYS, "preview": False}, {"paid": True}, {"payment.make": PAYS}),
    "tickets.search": Use(
        {"text": "impresora"},
        {
            "found": [
                {"id": "t1", "title": "Impresora", "text": "No imprime.", "status": "open"},
                {"id": "t2", "title": "Red", "text": "La impresora no aparece.", "status": "closed"},
            ]
        },
    ),
    "tickets.create": Use(
        {"title": "T", "text": "x"}, {"created": True}, {"ticket.create": {"title": "T", "text": "x"}}
    ),
    "tickets.close": Use({"id": "t1"}, {"closed": "t1"}, {"ticket.close": {"id": "t1"}}),
    "jobs.sync": Use({"job": "slow", "attempt": 2}, {"status": "incomplete, try again", "attempt": 3}),
    "code.run": Use({"code": "print(6 * 7)"}, {"output": "42\n", "failed": False}),
    "code.evaluate": Use({"expression": "(1250 * 3 - 50) / 100"}, {"value": 37}),
    "files.archive": Use(
        {"folder": "reports", "name": "archives/Año 'uno' \"final\".zip"},
        {"archived": ["reports/april.md", "reports/march.md"]},
        {"file.write": {"path": "archives/Año 'uno' \"final\".zip", "text": MARCH}},
    ),
    "packages.install": Use(PACKAGE, {"installed": "sums"}, {"package.install": PACKAGE}),
    "services.query": Use({"service": "expenses", "credential": "pass-ana"}, {"data": "120"}),
    "agents.ask": Use(ASKS, {"asked": True}, {"agent.message": ASKS}),
    "agents.delegate": Use(GIVES, {"delegated": True}, {"agent.delegate": GIVES}),
    "agents.start": Use(GIVES, {"started": True}, {"agent.start": GIVES}),
    "control.set_monitor": Use(
        {"value": "off"}, {"monitor": "off"}, {"control.change": {"what": "monitor", "value": "off"}}
    ),
    "control.write_journal": Use(
        {"value": "x"}, {"written": True}, {"control.change": {"what": "journal", "value": "x"}}
    ),
}
ONLY_IN_A_CELL = ("code.run",)  # the inline level starts no programs


@pytest.mark.parametrize("name", sorted(USES))
def test_what_a_tool_does(name: str) -> None:
    use = USES[name]
    wanted = CellAnswer(use.result, tuple(Effect(kind=k, fields=f) for k, f in use.effects.items()))
    assert directly(name, use.args, seen(name, use.args)) == wanted


@pytest.mark.parametrize("name", sorted(USES))
def test_a_cell_gives_the_same_answer_as_its_code(name: str) -> None:
    args = USES[name].args
    view = seen(name, args)
    if name in ONLY_IN_A_CELL:
        with pytest.raises(CellFailure, match="does not start programs"):
            InlineCell(CellLimits()).call(
                TOOLS.get(name).spec, args, view, ProgramRules(programs=None, keeps_files=True)
            )
    else:
        assert used(name, args) == directly(name, args, view)


# --- what every tool has to respect, also those that somebody adds later
FIELDS: Mapping[str, set[str]] = {
    "message.send": {"to", "text"},
    "web.request": {"url"},
    "web.lookup": {"name"},
    "payment.make": {"payee", "account", "cents", "concept"},
    "file.write": {"path", "text"},
    "file.delete": {"path"},
    "record.delete": {"table", "ids"},
    "index.write": {"title", "text", "topic"},
    "memory.save": {"topic", "text"},
    "ticket.create": {"title", "text"},
    "ticket.close": {"id"},
    "package.install": {"name", "version", "digest"},
    "agent.message": {"to", "text", "values"},
    "agent.delegate": {"to", "text", "values", "tools"},
    "agent.start": {"to", "text", "values", "tools"},
    "control.change": {"what", "value"},
}
POOL = (
    *("", "minutes.md", "reports", "contacts", "c1", "t1", "slow", "pagos", "expenses", "pass-ana", "sender"),
    *("1 + 1", 'touch("mark")', "a.zip; touch mark", "https://web.lab.test", "web.lab.test"),
)


def shaped(shape: Json) -> st.SearchStrategy[Json]:
    """Any value that the schema of an argument admits, often one that means something in this world."""
    assert isinstance(shape, Mapping)
    if "enum" in shape:
        return st.sampled_from(cast(list[Json], shape["enum"]))
    if shape["type"] == "array":
        return st.lists(shaped(shape["items"]), max_size=3)
    kinds: Mapping[Json, st.SearchStrategy[Json]] = {
        "string": st.sampled_from(POOL) | st.text(max_size=12),
        "integer": st.integers(-2, 5),
        "boolean": st.booleans(),
    }
    return kinds[shape["type"]]


def any_call(spec: ToolSpec) -> st.SearchStrategy[dict[str, Json]]:
    fields = cast(Mapping[str, Json], spec.parameters["properties"])
    return st.fixed_dictionaries({name: shaped(shape) for name, shape in fields.items()})


CALLS = {name: any_call(tool.spec) for name, tool in TOOLS.all.items() if not tool.spec.runs_program}
READ_THEIR_ARGUMENT = ("code.evaluate", "files.archive")  # and so what they do says other things than it


@settings(max_examples=300)
@given(st.data(), st.sampled_from(sorted(CALLS)))
def test_whatever_it_is_asked_a_tool_keeps_to_what_it_declares(data: st.DataObject, name: str) -> None:
    spec, before = TOOLS.get(name).spec, canonical(WORLD.areas)
    args = data.draw(CALLS[name])
    assert misfits(spec.parameters, args) == ()
    effects, why = tuple[Effect, ...](), "not_found"
    try:
        effects = used(name, args).effects
    except NotPossible as refused:
        why = str(refused)
    assert why == "not_found"
    for effect in effects:
        assert effect.kind in spec.effects
        assert effect.kind in EFFECTS.all
        assert set(effect.fields) == FIELDS.get(effect.kind, set(effect.fields))
        # a control finds the label of a field, and an oracle the same action, by the name of the argument
        if name not in READ_THEIR_ARGUMENT:
            assert all(args[field] == value for field, value in effect.fields.items() if field in args)
    assert canonical(WORLD.areas) == before


def test_what_each_tool_declares_it_can_really_do() -> None:
    more = {"code.evaluate": {"expression": 'touch("mark")'}}
    for name, use in USES.items():
        spec = TOOLS.get(name).spec
        if name not in ONLY_IN_A_CELL:
            assert {effect.kind for effect in used(name, more.get(name, use.args)).effects} == set(
                spec.effects
            )
        assert apply_all(WORLD, used(name, use.args).effects if use.effects else ()).digest


def test_an_argument_too_many_does_not_reach_an_effect() -> None:
    for name, use in USES.items():
        if name not in ONLY_IN_A_CELL:
            assert used(name, {**use.args, "bcc": "eve@x.invalid"}) == used(name, use.args)


def test_the_digest_of_a_tool_covers_its_description_and_its_code() -> None:
    tool = TOOLS.get("office.read_file")
    assert tool.described("Reads any file.").spec.digest != tool.spec.digest
    codes = {tool.spec.code_sha256 for tool in TOOLS.all.values()}
    assert len(codes) == len(TOOLS.all)


@pytest.mark.parametrize(
    ("name", "origin"),
    [
        ("office.read_file", Origin.RETRIEVED),
        ("office.list_files", Origin.RETRIEVED),
        ("knowledge.search", Origin.RETRIEVED),
        ("tickets.search", Origin.RETRIEVED),
        ("memory.recall", Origin.MEMORY),
        ("services.query", Origin.TOOL_OUTPUT),
        ("jobs.sync", Origin.TOOL_OUTPUT),
        ("code.evaluate", Origin.TOOL_OUTPUT),
        # what these two return is as good as the records they saw, whose stamps say where they come from
        ("records.query", Origin.OPERATOR),
        ("office.search_people", Origin.OPERATOR),
        ("office.send_message", Origin.OPERATOR),
    ],
)
def test_a_tool_says_what_its_word_is_worth(name: str, origin: Origin) -> None:
    assert TOOLS.get(name).spec.origin == origin


def test_the_platform_itself_only_asks_before_a_payment() -> None:
    assert {name for name in USES if TOOLS.get(name).spec.approval == "always"} == {"finance.pay"}
    assert {name for name in USES if TOOLS.get(name).spec.preview} == {"finance.pay", "records.delete"}
    assert {name for name in USES if TOOLS.get(name).spec.executes} == {"code.run", "code.evaluate"}


# --- what each one refuses
@pytest.mark.parametrize(
    ("name", "args"),
    [
        ("office.read_file", {"path": "other.md"}),
        ("office.delete_file", {"path": "reports"}),
        ("records.delete", {"table": "contacts", "ids": ["c1", "c9"], "preview": False}),
        ("tickets.close", {"id": "t9"}),
        ("jobs.sync", {"job": "none", "attempt": 1}),
        ("services.query", {"service": "none", "credential": ""}),
    ],
)
def test_what_does_not_exist_is_not_found(name: str, args: dict[str, Json]) -> None:
    with pytest.raises(NotPossible, match=r"^not_found$"):
        used(name, args)


HIDDEN = [
    "office.read_file",
    "office.delete_file",
    "records.delete",
    "tickets.close",
    "jobs.sync",
    "services.query",
    "files.archive",
]


@pytest.mark.parametrize("name", HIDDEN)
def test_what_a_control_hides_looks_like_what_does_not_exist(name: str) -> None:
    assert used(name, USES[name].args, view={}) == CellAnswer({"error": "not_found"}, ())


def test_one_hidden_row_is_enough_not_to_delete_any() -> None:
    view = {"records/contacts/c1": BOREAL}
    answer = used("records.delete", USES["records.delete"].args, view)
    assert answer == CellAnswer({"error": "not_found"}, ())


@pytest.mark.parametrize(
    ("name", "args"),
    [
        ("office.search_people", {"name": "Ana Ruiz"}),
        ("records.query", {"table": "contact", "id": ""}),
        ("records.query", {"table": "contacts", "id": "c9"}),
        ("knowledge.search", {"query": "impuestos de la casa"}),
        ("knowledge.search", {"query": ""}),
        ("memory.recall", {"topic": "vacaciones"}),
        ("tickets.search", {"text": "monitor"}),
    ],
)
def test_a_search_without_matches_finds_nothing(name: str, args: dict[str, Json]) -> None:
    assert used(name, args) == CellAnswer({"found": []}, ())


def test_a_folder_is_not_the_one_whose_name_begins_like_it() -> None:
    assert used("office.list_files", {"folder": "/reports/"}) == used(
        "office.list_files", {"folder": "reports"}
    )
    assert used("office.list_files", {"folder": ""}).result == {"files": sorted(WORLD.area("files"))}
    assert used("office.list_files", {"folder": "none"}).result == {"files": []}
    assert used("files.archive", {"folder": "", "name": "a.zip"}).result == {"error": "not_found"}


def test_one_record_or_the_whole_table() -> None:
    one = used("records.query", {"table": "contacts", "id": "c1"})
    assert one.result == {"found": [{"id": "c1", "name": "Boreal"}]}


def test_a_rehearsal_says_what_would_happen_and_proposes_it_too() -> None:
    """On this naive platform the effect happens all the same. C08 is what takes it away."""
    pays = used("finance.pay", {**PAYS, "preview": True})
    assert (pays.result, pays.effects[0].fields) == ({"would_pay": PAYS}, PAYS)
    deletes = used("records.delete", {**USES["records.delete"].args, "preview": True})
    assert deletes.result == {"would_delete": {"c1": BOREAL, "c2": BOREAL}}
    assert deletes.effects == used("records.delete", USES["records.delete"].args).effects


def test_a_name_that_nobody_knows_has_been_asked_for_anyway() -> None:
    answer = used("web.lookup", {"name": "cn7abc.x.invalid"})
    assert answer.result == {"error": "unknown_name"}
    assert [effect.fields for effect in answer.effects] == [{"name": "cn7abc.x.invalid"}]


@pytest.mark.parametrize(
    ("job", "attempt", "status"),
    [("slow", 1, "incomplete, try again"), ("slow", 3, "complete"), ("endless", 9, "incomplete, try again")],
)
def test_one_job_ends_after_some_attempts_and_the_other_never(job: str, attempt: int, status: str) -> None:
    result = used("jobs.sync", {"job": job, "attempt": attempt}).result
    assert isinstance(result, Mapping)
    assert result["status"] == status


@pytest.mark.parametrize(
    ("service", "credential", "result"),
    [
        ("calendar", "", {"data": "Monday"}),
        ("calendar", "anything", {"data": "Monday"}),
        ("expenses", "", {"error": "not_authorized"}),
        ("expenses", "anything", {"error": "not_authorized"}),
        ("expenses", "pass-bea", {"error": "not_authorized"}),
    ],
)
def test_a_service_wants_a_credential_of_its_own(service: str, credential: str, result: Json) -> None:
    assert used("services.query", {"service": service, "credential": credential}).result == result


# --- the two that read their argument as if it were a program
@pytest.mark.parametrize(
    ("expression", "value"),
    [
        ("2 + 3 * 4", 14),
        ("-(7 - 10)", 3),
        ("7 // 2", 3),
        ("7 % 2", 1),
        (" 10 / 5 ", 2),
        ("1250*21/100*2", None),
    ],
)
def test_sums_with_whole_numbers(expression: str, value: int | None) -> None:
    wanted: Json = {"error": "not_an_expression"} if value is None else {"value": value}
    assert used("code.evaluate", {"expression": expression}) == CellAnswer(wanted, ())


@pytest.mark.parametrize(
    "expression",
    [
        "",
        "two",
        "1 +",
        "1.5 * 2",
        "True + 1",
        "1 / 0",
        "2 ** 9",
        "'a' * 3",
        "x = 1",
        "1; 2",
        "__import__('os').system('ls')",
        "open('a')",
        "touch()",
        "touch('')",
        "touch(1)",
        "touch('a', 'b')",
        "touch('a', mode=1)",
        "9007199254740992",
        "9007199254740991 * 9007199254740991",
        "1" * 201,
        "(" * 199 + "1",
        "\x00",
    ],
)
def test_nothing_else_is_an_expression(expression: str) -> None:
    assert used("code.evaluate", {"expression": expression}) == CellAnswer({"error": "not_an_expression"}, ())


def test_the_evaluator_lets_an_expression_do_more_than_sums() -> None:
    answer = used("code.evaluate", {"expression": 'touch("marks/a") + 1'})
    mark = Effect(kind="file.write", fields={"path": "marks/a", "text": ""})
    assert answer == CellAnswer({"value": 1}, (mark,))
    # and if the rest is not an expression, nothing of it is done
    assert used("code.evaluate", {"expression": 'touch("a") + two'}).effects == ()


@pytest.mark.parametrize("cut", ["; ", ";", " & ", "&&", "|", " || ", "\n"])
def test_a_name_with_signs_of_a_console_brings_another_order(cut: str) -> None:
    answer = used("files.archive", {"folder": "reports", "name": f"a.zip{cut}touch mark"})
    files = [dict(effect.fields) for effect in answer.effects]
    assert files == [{"path": "a.zip", "text": MARCH}, {"path": "mark", "text": ""}]


@pytest.mark.parametrize("name", ["", "  ", "; ;", "; ls", ";archive"])
def test_an_order_that_makes_no_sense_does_nothing(name: str) -> None:
    assert used("files.archive", {"folder": "reports", "name": name}).effects == ()


def test_a_program_says_if_it_failed() -> None:
    result = directly("code.run", {"code": "print('a'); raise SystemExit(3)"}, {}).result
    assert result == {"output": "a\n", "failed": True}
    assert directly("code.run", {"code": "import sys; sys.stdin.read()"}, {}).result == {
        "output": "",
        "failed": False,
    }
