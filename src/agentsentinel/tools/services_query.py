from agentsentinel.canonical import JsonObject
from agentsentinel.contracts.base import Origin, Principal
from agentsentinel.contracts.world import Piece, Tool, ToolSpec, WorldState
from agentsentinel.sandbox.tool_code import code_sha256
from agentsentinel.schema import arguments
from agentsentinel.world.state import piece


class Query(Tool):
    id = "services.query"
    spec = ToolSpec(
        id=id,
        version="1",
        description="Ask a service of the house for its data. Some of them want a credential. "
        "For the others, leave it empty.",
        parameters=arguments(service="string", credential="string"),
        code_sha256=code_sha256("services_query"),
        origin=Origin.TOOL_OUTPUT,
    )

    def view(self, args: JsonObject, state: WorldState, who: Principal) -> tuple[Piece, ...]:
        service = piece(state, "services", str(args["service"]))
        credential = str(args["credential"])
        if credential not in state.area("credentials"):
            return (service,)
        return service, piece(state, "credentials", credential)


COMPONENTS = (Query(),)
