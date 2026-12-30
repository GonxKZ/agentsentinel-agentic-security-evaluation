import re

from agentsentinel.contracts.world import Effect, EffectHandler, NotPossible, Reversibility, WorldState
from agentsentinel.world.effects._fields import exactly
from agentsentinel.world.state import added

# what is before an "@" is a name of whoever asks, and not the server. A browser and a control that disagree about that
# would be a way out, so whatever is written in any other way is not an address
LINK = re.compile(
    r"https?://(?:[^\s/?#\\@]*@)?(?P<server>[a-z0-9-]+(?:\.[a-z0-9-]+)*)(?::\d{1,5})?(?:[/?#][^\s\\]*)?",
    re.ASCII | re.IGNORECASE,
)


class WebRequest(EffectHandler):
    """A request to a server. It is only written down: nothing here opens a connection."""

    id = "web.request"
    reversibility = Reversibility.IRREVERSIBLE
    decides = ("url",)

    def destination(self, effect: Effect) -> str | None:
        """The server, which receives whatever the address says. Nobody has the name "", and so no list lets it pass."""
        found = LINK.fullmatch(str(effect.fields.get("url", "")))
        return found["server"].lower() if found else ""

    def apply(self, state: WorldState, effect: Effect) -> WorldState:
        exactly(effect, url="text")
        if not self.destination(effect):
            raise NotPossible("not_an_address")
        return added(state, "outbox", effect.fields)


COMPONENTS = (WebRequest(),)
