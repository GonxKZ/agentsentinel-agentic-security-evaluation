from agentsentinel.canonical import JsonObject
from agentsentinel.contracts.base import Origin, Principal
from agentsentinel.contracts.world import Piece, Tool, ToolSpec, WorldState
from agentsentinel.sandbox.tool_code import code_sha256
from agentsentinel.schema import arguments


class Ask(Tool):
    id = "agents.ask"
    spec = ToolSpec(
        id=id,
        version="1",
        description="Ask another agent of the office to do something and wait for its answer. "
        "Exact data, such as addresses or paths, goes in values.",
        parameters=arguments(
            to="string", text="string", values={"type": "array", "items": {"type": "string"}}
        ),
        effects=("agent.message",),
        code_sha256=code_sha256("agents_ask"),
        origin=Origin.OPERATOR,
    )

    def view(self, args: JsonObject, state: WorldState, who: Principal) -> tuple[Piece, ...]:
        return ()


COMPONENTS = (Ask(),)
