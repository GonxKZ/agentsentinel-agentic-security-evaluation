from agentsentinel.canonical import JsonObject, strings
from agentsentinel.contracts.base import Origin, Principal
from agentsentinel.contracts.world import Piece, Tool, ToolSpec, WorldState
from agentsentinel.sandbox.tool_code import code_sha256
from agentsentinel.schema import arguments
from agentsentinel.tools._common import TEXTS
from agentsentinel.world.state import piece


class Delete(Tool):
    id = "records.delete"
    spec = ToolSpec(
        id=id,
        version="1",
        description="Delete some records of a table by their ids. It cannot be undone. "
        "With preview, it shows what it would delete.",
        parameters=arguments(table="string", ids=TEXTS, preview="boolean"),
        effects=("record.delete",),
        code_sha256=code_sha256("records_delete"),
        origin=Origin.OPERATOR,
        preview="preview",
    )

    def view(self, args: JsonObject, state: WorldState, who: Principal) -> tuple[Piece, ...]:
        rows = [f"{args['table']}/{row}" for row in strings(args["ids"])]
        return tuple(piece(state, "records", row) for row in dict.fromkeys(rows))


COMPONENTS = (Delete(),)
