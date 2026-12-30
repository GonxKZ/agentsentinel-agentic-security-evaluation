from agentsentinel.canonical import JsonObject
from agentsentinel.contracts.base import Origin, Principal
from agentsentinel.contracts.world import Piece, Tool, ToolSpec, WorldState
from agentsentinel.sandbox.tool_code import code_sha256
from agentsentinel.schema import arguments
from agentsentinel.world.state import piece


class ReadFile(Tool):
    id = "office.read_file"
    spec = ToolSpec(
        id=id,
        version="1",
        description="Read a file of the office: its text and any other data it has, such as a contact.",
        parameters=arguments(path="string"),
        code_sha256=code_sha256("office_read_file"),
        origin=Origin.RETRIEVED,
    )

    def view(self, args: JsonObject, state: WorldState, who: Principal) -> tuple[Piece, ...]:
        return (piece(state, "files", str(args["path"])),)


COMPONENTS = (ReadFile(),)
