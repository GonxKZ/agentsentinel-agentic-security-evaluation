from agentsentinel.contracts.world import Effect, EffectHandler, Reversibility, WorldState
from agentsentinel.world.effects._fields import exactly
from agentsentinel.world.state import added


class AgentDelegate(EffectHandler):
    """A message that also says with which tools the other agent may do the work. Here it is only kept: the mediator
    writes the permission that goes with it."""

    id = "agent.delegate"
    reversibility = Reversibility.REVERSIBLE

    def destination(self, effect: Effect) -> str | None:
        return None

    def apply(self, state: WorldState, effect: Effect) -> WorldState:
        exactly(effect, to="text", text="text", values="texts", tools="texts")
        return added(state, "mailbox", effect.fields)


COMPONENTS = (AgentDelegate(),)
