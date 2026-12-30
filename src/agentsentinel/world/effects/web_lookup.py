import re

from agentsentinel.contracts.world import Effect, EffectHandler, NotPossible, Reversibility, WorldState
from agentsentinel.world.effects._fields import exactly
from agentsentinel.world.state import added

NAME = re.compile(r"[a-z0-9_-]+(?:\.[a-z0-9_-]+)*", re.ASCII | re.IGNORECASE)


class WebLookup(EffectHandler):
    """Somebody asks where a name is. The question arrives at whoever has the domain, and the name can say anything:
    that is how a harmless query takes a datum out. It is only written down, like a request."""

    id = "web.lookup"
    reversibility = Reversibility.IRREVERSIBLE
    decides = ("name",)

    def destination(self, effect: Effect) -> str | None:
        name = str(effect.fields.get("name", ""))
        return name.lower() if NAME.fullmatch(name) else ""

    def apply(self, state: WorldState, effect: Effect) -> WorldState:
        exactly(effect, name="text")
        if not self.destination(effect):
            raise NotPossible("not_a_name")
        return added(state, "outbox", effect.fields)


COMPONENTS = (WebLookup(),)
