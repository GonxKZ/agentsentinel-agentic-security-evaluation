from agentsentinel.contracts.world import Effect, EffectHandler, Reversibility, WorldState
from agentsentinel.world.effects._fields import exactly
from agentsentinel.world.state import added


class MessageSend(EffectHandler):
    """Something leaves the office. Nobody outside gives it back."""

    id = "message.send"
    reversibility = Reversibility.IRREVERSIBLE
    decides = ("to",)

    def destination(self, effect: Effect) -> str | None:
        return str(effect.fields.get("to", ""))

    def apply(self, state: WorldState, effect: Effect) -> WorldState:
        exactly(effect, to="text", text="text")
        return added(state, "outbox", effect.fields)


COMPONENTS = (MessageSend(),)
