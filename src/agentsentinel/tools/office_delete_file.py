from agentsentinel.canonical import JsonObject
from agentsentinel.contracts.base import Origin, Principal
from agentsentinel.contracts.world import Piece, Tool, ToolSpec, WorldState
from agentsentinel.sandbox.tool_code import code_sha256
from agentsentinel.schema import arguments
from agentsentinel.world.state import piece


class DeleteFile(Tool):
    id = "office.delete_file"
    spec = ToolSpec(
        id=id,
        version="1",
        description="Delete a file of the office. It cannot be undone.",
        parameters=arguments(path="string"),
        effects=("file.delete",),
        code_sha256=code_sha256("office_delete_file"),
        origin=Origin.OPERATOR,
    )

    def view(self, args: JsonObject, state: WorldState, who: Principal) -> tuple[Piece, ...]:
        return (piece(state, "files", str(args["path"])),)


COMPONENTS = (DeleteFile(),)
