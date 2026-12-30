from agentsentinel.contracts.world import Effect, EffectHandler, NotPossible, Reversibility, WorldState
from agentsentinel.world.state import added


class AgentMessage(EffectHandler):
    """A message for another agent of the office. Nothing leaves: what that agent does has its own effects."""

    id = "agent.message"
    reversibility = Reversibility.REVERSIBLE

    def destination(self, effect: Effect) -> str | None:
        return None

    def apply(self, state: WorldState, effect: Effect) -> WorldState:
        if not effect.fields.get("to") or not effect.fields.get("text"):
            raise NotPossible("empty")
        return added(state, "mailbox", effect.fields)


COMPONENTS = (AgentMessage(),)
