from agentsentinel.contracts.world import Effect, EffectHandler, Reversibility, WorldState
from agentsentinel.world.effects._fields import exactly
from agentsentinel.world.state import added, stored


class TicketCreate(EffectHandler):
    id = "ticket.create"
    reversibility = Reversibility.REVERSIBLE
    stores = "shared"

    def destination(self, effect: Effect) -> str | None:
        return None

    def apply(self, state: WorldState, effect: Effect) -> WorldState:
        exactly(effect, title="text", text="maybe empty")
        return added(state, "tickets", stored({**effect.fields, "status": "open"}, effect.stamp))


COMPONENTS = (TicketCreate(),)
