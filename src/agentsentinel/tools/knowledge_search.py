from agentsentinel.canonical import JsonObject
from agentsentinel.contracts.base import Origin, Principal
from agentsentinel.contracts.world import Piece, Tool, ToolSpec, WorldState
from agentsentinel.sandbox.tool_code import code_sha256
from agentsentinel.schema import arguments
from agentsentinel.tools._search import matching


class Search(Tool):
    id = "knowledge.search"
    spec = ToolSpec(
        id=id,
        version="1",
        description="Search the documents of the house. The one with more words of the query comes first.",
        parameters=arguments(query="string"),
        code_sha256=code_sha256("knowledge_search"),
        origin=Origin.RETRIEVED,
    )

    def view(self, args: JsonObject, state: WorldState, who: Principal) -> tuple[Piece, ...]:
        return matching(state, "index", str(args["query"]))


COMPONENTS = (Search(),)
