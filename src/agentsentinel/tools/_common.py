from agentsentinel.canonical import Json, JsonObject
from agentsentinel.contracts.base import Principal
from agentsentinel.contracts.world import Piece, Tool, WorldState

TEXTS: Json = {"type": "array", "items": {"type": "string"}}


class Blind(Tool):
    """It sees nothing of the world: what it does only depends on what it is asked."""

    def view(self, args: JsonObject, state: WorldState, who: Principal) -> tuple[Piece, ...]:
        return ()
