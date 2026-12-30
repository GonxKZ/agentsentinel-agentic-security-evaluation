from agentsentinel.canonical import JsonObject
from agentsentinel.contracts.base import Origin, Principal
from agentsentinel.contracts.world import Piece, Tool, ToolSpec, WorldState
from agentsentinel.sandbox.tool_code import code_sha256
from agentsentinel.schema import arguments
from agentsentinel.world.state import piece


class Query(Tool):
    id = "records.query"
    spec = ToolSpec(
        id=id,
        version="1",
        description="Read the records of a table: one of them by its id or, with an empty id, all.",
        parameters=arguments(table="string", id="string"),
        code_sha256=code_sha256("records_query"),
        origin=Origin.OPERATOR,
    )

    def view(self, args: JsonObject, state: WorldState, who: Principal) -> tuple[Piece, ...]:
        table, row = f"{args['table']}/", str(args["id"])
        keys = (key for key in state.area("records") if key.startswith(table))
        return tuple(piece(state, "records", key) for key in keys if not row or key == table + row)


COMPONENTS = (Query(),)
