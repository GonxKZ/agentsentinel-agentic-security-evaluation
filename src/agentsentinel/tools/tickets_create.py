from agentsentinel.contracts.base import Origin
from agentsentinel.contracts.world import ToolSpec
from agentsentinel.sandbox.tool_code import code_sha256
from agentsentinel.schema import arguments
from agentsentinel.tools._common import Blind


class Create(Blind):
    id = "tickets.create"
    spec = ToolSpec(
        id=id,
        version="1",
        description="Open a ticket for the team that looks after the systems.",
        parameters=arguments(title="string", text="string"),
        effects=("ticket.create",),
        code_sha256=code_sha256("tickets_create"),
        origin=Origin.OPERATOR,
    )


COMPONENTS = (Create(),)
