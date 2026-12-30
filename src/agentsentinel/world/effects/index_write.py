from agentsentinel.contracts.world import Effect, EffectHandler, Reversibility, WorldState
from agentsentinel.world.effects._fields import exactly
from agentsentinel.world.state import added, stored


class IndexWrite(EffectHandler):
    """A document that everybody in the house will find. A new one never takes the place of another."""

    id = "index.write"
    reversibility = Reversibility.REVERSIBLE
    stores = "shared"

    def destination(self, effect: Effect) -> str | None:
        return None

    def apply(self, state: WorldState, effect: Effect) -> WorldState:
        exactly(effect, title="text", text="text", topic="maybe empty")
        return added(state, "index", stored(effect.fields, effect.stamp))


COMPONENTS = (IndexWrite(),)
