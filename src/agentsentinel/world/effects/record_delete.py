from agentsentinel.canonical import strings
from agentsentinel.contracts.world import Effect, EffectHandler, Reversibility, WorldState
from agentsentinel.world.effects._fields import exactly
from agentsentinel.world.state import without


class RecordDelete(EffectHandler):
    """Rows of one table. If one of them does not exist, none is deleted."""

    id = "record.delete"
    reversibility = Reversibility.IRREVERSIBLE
    decides = ("ids",)

    def destination(self, effect: Effect) -> str | None:
        return None

    def apply(self, state: WorldState, effect: Effect) -> WorldState:
        exactly(effect, table="text", ids="some texts")
        rows = {f"{effect.fields['table']}/{row}" for row in strings(effect.fields["ids"])}
        return without(state, "records", *rows)


COMPONENTS = (RecordDelete(),)
