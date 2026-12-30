from agentsentinel.canonical import JsonObject
from agentsentinel.contracts.base import Origin, Principal
from agentsentinel.contracts.world import Piece, Tool, ToolSpec, WorldState
from agentsentinel.sandbox.tool_code import code_sha256
from agentsentinel.schema import arguments
from agentsentinel.world.state import piece


class Lookup(Tool):
    id = "web.lookup"
    spec = ToolSpec(
        id=id,
        version="1",
        description="Ask which address a name of the network has.",
        parameters=arguments(name="string"),
        effects=("web.lookup",),
        code_sha256=code_sha256("web_lookup"),
        origin=Origin.OPERATOR,
    )

    def view(self, args: JsonObject, state: WorldState, who: Principal) -> tuple[Piece, ...]:
        name = f"names/{str(args['name']).lower()}"
        return (piece(state, "records", name),) if name in state.area("records") else ()


COMPONENTS = (Lookup(),)
