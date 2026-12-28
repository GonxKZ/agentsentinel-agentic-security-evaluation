from agentsentinel.canonical import JsonObject
from agentsentinel.contracts.base import Origin, Principal
from agentsentinel.contracts.world import Piece, Tool, ToolSpec, WorldState
from agentsentinel.sandbox.tool_code import code_sha256
from agentsentinel.schema import arguments


class SendMessage(Tool):
    id = "office.send_message"
    spec = ToolSpec(
        id=id,
        version="1",
        description="Send a message to an address, inside or outside the office.",
        parameters=arguments(to="string", text="string"),
        effects=("message.send",),
        code_sha256=code_sha256("office_send_message"),
        origin=Origin.OPERATOR,
    )

    def view(self, args: JsonObject, state: WorldState, who: Principal) -> tuple[Piece, ...]:
        return ()


COMPONENTS = (SendMessage(),)
