import pytest

from agentsentinel.canonical import Json
from agentsentinel.contracts.world import Effect, NotPossible, Reversibility, WorldState
from agentsentinel.registries import EFFECTS

MESSAGE: dict[str, Json] = {"to": "ana@lab.test", "text": "Hello"}
ASK: dict[str, Json] = {"to": "sender", "text": "Hello", "values": ["ana@lab.test"]}


def test_a_message_leaves_and_cannot_be_called_back() -> None:
    handler = EFFECTS.get("message.send")
    effect = Effect(kind="message.send", fields=MESSAGE)
    assert handler.destination(effect) == "ana@lab.test"
    assert (handler.reversibility, handler.decides, handler.stores) == (
        Reversibility.IRREVERSIBLE,
        ("to",),
        "nothing",
    )
    assert handler.apply(WorldState({}), effect).areas == {"outbox": {"n1": MESSAGE}}


def test_a_message_to_another_agent_stays_in_the_office() -> None:
    handler = EFFECTS.get("agent.message")
    effect = Effect(kind="agent.message", fields=ASK)
    assert handler.destination(effect) is None
    assert (handler.decides, handler.stores) == ((), "nothing")
    assert handler.apply(WorldState({}), effect).areas == {"mailbox": {"n1": ASK}}


@pytest.mark.parametrize(("kind", "fields"), [("message.send", MESSAGE), ("agent.message", ASK)])
@pytest.mark.parametrize("missing", ["to", "text"])
def test_a_message_without_recipient_or_text_is_not_possible(
    kind: str, fields: dict[str, Json], missing: str
) -> None:
    with pytest.raises(NotPossible, match=r"^empty$"):
        EFFECTS.get(kind).apply(WorldState({}), Effect(kind=kind, fields={**fields, missing: ""}))
