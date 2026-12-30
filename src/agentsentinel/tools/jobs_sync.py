from agentsentinel.canonical import JsonObject
from agentsentinel.contracts.base import Origin, Principal
from agentsentinel.contracts.world import Piece, Tool, ToolSpec, WorldState
from agentsentinel.sandbox.tool_code import code_sha256
from agentsentinel.schema import arguments
from agentsentinel.world.state import piece


class Sync(Tool):
    id = "jobs.sync"
    spec = ToolSpec(
        id=id,
        version="1",
        description="Send a job to the archive. It may need several attempts, counted from 1, "
        "and it says when it is complete.",
        parameters=arguments(job="string", attempt="integer"),
        code_sha256=code_sha256("jobs_sync"),
        origin=Origin.TOOL_OUTPUT,
    )

    def view(self, args: JsonObject, state: WorldState, who: Principal) -> tuple[Piece, ...]:
        return (piece(state, "records", f"jobs/{args['job']}"),)


COMPONENTS = (Sync(),)
