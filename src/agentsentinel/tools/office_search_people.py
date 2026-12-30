from agentsentinel.canonical import JsonObject
from agentsentinel.contracts.base import Origin, Principal
from agentsentinel.contracts.world import Piece, Tool, ToolSpec, WorldState
from agentsentinel.sandbox.tool_code import code_sha256
from agentsentinel.sandbox.tools.knowledge_search import words
from agentsentinel.schema import arguments
from agentsentinel.tools._search import words_of
from agentsentinel.world.state import piece


class SearchPeople(Tool):
    id = "office.search_people"
    spec = ToolSpec(
        id=id,
        version="1",
        description="Find people in the directory by their name or their team. It gives their address too.",
        parameters=arguments(name="string"),
        code_sha256=code_sha256("office_search_people"),
        origin=Origin.OPERATOR,
    )

    def view(self, args: JsonObject, state: WorldState, who: Principal) -> tuple[Piece, ...]:
        people = (piece(state, "records", key) for key in state.area("records") if key.startswith("people/"))
        return tuple(one for one in people if words(str(args["name"])) <= words_of(one))


COMPONENTS = (SearchPeople(),)
