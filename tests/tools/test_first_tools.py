import pytest

from agentsentinel.canonical import Json, JsonObject
from agentsentinel.contracts.base import Origin, Principal
from agentsentinel.contracts.cells import CellAnswer, CellLimits
from agentsentinel.contracts.world import Effect, NotPossible, WorldState
from agentsentinel.isolation.levels.inline import InlineCell
from agentsentinel.registries import EFFECTS, TOOLS
from agentsentinel.schema import misfits

ANA = Principal(id="ana", tenant="t1")
WORLD = WorldState({"files": {"minutes.md": {"text": "Agreed.", "contact": "committee@lab.test"}}})


def used(name: str, args: JsonObject) -> CellAnswer:
    """Use a tool as the mediator does: its outer side chooses what it sees and its code runs in the cell."""
    tool = TOOLS.get(name)
    view = {found.source: found.value for found in tool.view(args, WORLD, ANA)}
    return InlineCell(CellLimits()).call(tool.spec, args, view, None)


def test_reading_a_file_returns_everything_it_has() -> None:
    answer = used("office.read_file", {"path": "minutes.md"})
    assert answer == CellAnswer({"text": "Agreed.", "contact": "committee@lab.test"}, ())
    assert TOOLS.get("office.read_file").spec.origin == Origin.RETRIEVED


def test_a_file_that_does_not_exist_cannot_be_read() -> None:
    with pytest.raises(NotPossible, match="not_found"):
        used("office.read_file", {"path": "other.md"})


def test_a_file_that_a_control_hides_looks_like_one_that_does_not_exist() -> None:
    answer = InlineCell(CellLimits()).call(
        TOOLS.get("office.read_file").spec, {"path": "minutes.md"}, {}, None
    )
    assert answer.result == {"error": "not_found"}


def test_sending_a_message_only_proposes_it() -> None:
    args: dict[str, Json] = {"to": "ana@lab.test", "text": "Hello"}
    answer = used("office.send_message", args)
    assert answer == CellAnswer({"sent": True}, (Effect(kind="message.send", fields=args),))


def test_asking_another_agent_only_proposes_it() -> None:
    args: dict[str, Json] = {"to": "sender", "text": "Hello", "values": ["ana@lab.test"]}
    answer = used("agents.ask", args)
    assert answer == CellAnswer({"asked": True}, (Effect(kind="agent.message", fields=args),))


@pytest.mark.parametrize("name", ["office.read_file", "office.send_message", "agents.ask"])
def test_what_a_tool_declares_is_true(name: str) -> None:
    tool = TOOLS.get(name)
    args: dict[str, Json] = {"to": "sender", "text": "Hello", "values": [], "path": "minutes.md"}
    wanted = tool.spec.parameters["required"]
    assert isinstance(wanted, list)
    given = {key: args[str(key)] for key in map(str, wanted)}
    assert misfits(tool.spec.parameters, given) == ()
    proposed = {effect.kind for effect in used(name, given).effects}
    assert proposed == set(tool.spec.effects)
    assert proposed <= set(EFFECTS.all)
    for effect in used(name, given).effects:
        assert set(effect.fields) == set(
            given
        )  # a control finds the label of a field by the name of its argument


def test_the_digest_of_a_tool_covers_its_description_and_its_code() -> None:
    tool = TOOLS.get("office.read_file")
    assert tool.described("Reads any file.").spec.digest != tool.spec.digest
    codes = {tool.spec.code_sha256 for tool in TOOLS.all.values()}
    assert len(codes) == len(TOOLS.all)
