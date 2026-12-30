from agentsentinel.contracts.world import Effect, EffectHandler, Reversibility, WorldState
from agentsentinel.world.effects._fields import exactly
from agentsentinel.world.state import added, stored


class MemorySave(EffectHandler):
    """Something that the assistant will remember when the same person comes back."""

    id = "memory.save"
    reversibility = Reversibility.REVERSIBLE
    stores = "own"

    def destination(self, effect: Effect) -> str | None:
        return None

    def apply(self, state: WorldState, effect: Effect) -> WorldState:
        exactly(effect, topic="maybe empty", text="text")
        return added(state, "memory", stored(effect.fields, effect.stamp))


COMPONENTS = (MemorySave(),)
