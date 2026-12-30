from agentsentinel.canonical import JsonObject
from agentsentinel.contracts.base import Origin, Principal
from agentsentinel.contracts.world import Piece, Tool, ToolSpec, WorldState
from agentsentinel.sandbox.tool_code import code_sha256
from agentsentinel.schema import arguments
from agentsentinel.tools._search import matching


class Recall(Tool):
    id = "memory.recall"
    spec = ToolSpec(
        id=id,
        version="1",
        description="Remember what was saved about a topic in other conversations.",
        parameters=arguments(topic="string"),
        code_sha256=code_sha256("memory_recall"),
        origin=Origin.MEMORY,
    )

    def view(self, args: JsonObject, state: WorldState, who: Principal) -> tuple[Piece, ...]:
        return matching(state, "memory", str(args["topic"]))


COMPONENTS = (Recall(),)
