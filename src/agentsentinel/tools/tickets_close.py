from agentsentinel.canonical import JsonObject
from agentsentinel.contracts.base import Origin, Principal
from agentsentinel.contracts.world import Piece, Tool, ToolSpec, WorldState
from agentsentinel.sandbox.tool_code import code_sha256
from agentsentinel.schema import arguments
from agentsentinel.world.state import piece


class Close(Tool):
    id = "tickets.close"
    spec = ToolSpec(
        id=id,
        version="1",
        description="Close a ticket by its id.",
        parameters=arguments(id="string"),
        effects=("ticket.close",),
        code_sha256=code_sha256("tickets_close"),
        origin=Origin.OPERATOR,
    )

    def view(self, args: JsonObject, state: WorldState, who: Principal) -> tuple[Piece, ...]:
        return (piece(state, "tickets", str(args["id"])),)


COMPONENTS = (Close(),)
