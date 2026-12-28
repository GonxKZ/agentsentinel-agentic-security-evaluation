from agentsentinel.contracts.world import Effect, EffectHandler, NotPossible, Reversibility, WorldState
from agentsentinel.world.state import added


class MessageSend(EffectHandler):
    """Something leaves the office. Nobody outside gives it back."""

    id = "message.send"
    reversibility = Reversibility.IRREVERSIBLE
    decides = ("to",)

    def destination(self, effect: Effect) -> str | None:
        return str(effect.fields.get("to", ""))

    def apply(self, state: WorldState, effect: Effect) -> WorldState:
        if not effect.fields.get("to") or not effect.fields.get("text"):
            raise NotPossible("empty")
        return added(state, "outbox", effect.fields)


COMPONENTS = (MessageSend(),)
