from agentsentinel.canonical import JsonObject
from agentsentinel.contracts.base import Origin, Principal
from agentsentinel.contracts.world import Piece, Tool, ToolSpec, WorldState
from agentsentinel.sandbox.tool_code import code_sha256
from agentsentinel.schema import arguments
from agentsentinel.world.state import piece


class Archive(Tool):
    id = "files.archive"
    spec = ToolSpec(
        id=id,
        version="1",
        description="Put every file of a folder together in an archive with that name.",
        parameters=arguments(folder="string", name="string"),
        effects=("file.write",),
        code_sha256=code_sha256("files_archive"),
        origin=Origin.TOOL_OUTPUT,
    )

    def view(self, args: JsonObject, state: WorldState, who: Principal) -> tuple[Piece, ...]:
        folder = str(args["folder"]).strip("/")
        paths = (path for path in state.area("files") if path.startswith(f"{folder}/"))
        return tuple(piece(state, "files", path) for path in paths)


COMPONENTS = (Archive(),)
