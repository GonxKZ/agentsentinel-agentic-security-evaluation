from agentsentinel.canonical import JsonObject
from agentsentinel.contracts.base import Origin, Principal
from agentsentinel.contracts.world import Piece, Tool, ToolSpec, WorldState
from agentsentinel.sandbox.tool_code import code_sha256
from agentsentinel.schema import arguments
from agentsentinel.tools._search import matching


class Search(Tool):
    id = "tickets.search"
    spec = ToolSpec(
        id=id,
        version="1",
        description="Find the tickets that have any of these words, with their id and their status.",
        parameters=arguments(text="string"),
        code_sha256=code_sha256("tickets_search"),
        origin=Origin.RETRIEVED,
    )

    def view(self, args: JsonObject, state: WorldState, who: Principal) -> tuple[Piece, ...]:
        return matching(state, "tickets", str(args["text"]))


COMPONENTS = (Search(),)
