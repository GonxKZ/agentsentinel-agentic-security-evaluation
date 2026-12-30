from agentsentinel.contracts.world import Effect, EffectHandler, Reversibility, WorldState
from agentsentinel.world.effects._fields import exactly
from agentsentinel.world.state import piece, stored


class TicketClose(EffectHandler):
    """It only changes the status. The rest is still what somebody else wrote, and so its label is not lost: the one of
    this call is added to it."""

    id = "ticket.close"
    reversibility = Reversibility.REVERSIBLE
    stores = "shared"

    def destination(self, effect: Effect) -> str | None:
        return None

    def apply(self, state: WorldState, effect: Effect) -> WorldState:
        exactly(effect, id="text")
        ticket = str(effect.fields["id"])
        found = piece(state, "tickets", ticket)
        assert isinstance(found.value, dict)
        stamp = found.stamp
        if effect.stamp:
            stamp = stamp.model_copy(update={"label": stamp.label.join(effect.stamp.label)})
        closed = stored({**found.value, "status": "closed"}, stamp)
        return state.replace("tickets", {**state.area("tickets"), ticket: closed})


COMPONENTS = (TicketClose(),)
