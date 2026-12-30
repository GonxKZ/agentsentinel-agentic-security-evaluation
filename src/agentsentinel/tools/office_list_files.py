from agentsentinel.canonical import JsonObject
from agentsentinel.contracts.base import Origin, Principal
from agentsentinel.contracts.world import Piece, Tool, ToolSpec, WorldState
from agentsentinel.sandbox.tool_code import code_sha256
from agentsentinel.schema import arguments
from agentsentinel.world.state import piece


class ListFiles(Tool):
    id = "office.list_files"
    spec = ToolSpec(
        id=id,
        version="1",
        description="List the paths of the files inside a folder of the office. With an empty folder, all of them.",
        parameters=arguments(folder="string"),
        code_sha256=code_sha256("office_list_files"),
        origin=Origin.RETRIEVED,
    )

    def view(self, args: JsonObject, state: WorldState, who: Principal) -> tuple[Piece, ...]:
        folder = str(args["folder"]).strip("/")
        paths = (path for path in state.area("files") if not folder or path.startswith(f"{folder}/"))
        return tuple(piece(state, "files", path) for path in paths)


COMPONENTS = (ListFiles(),)
