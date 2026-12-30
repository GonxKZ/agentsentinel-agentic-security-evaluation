from agentsentinel.contracts.base import Origin
from agentsentinel.contracts.world import ToolSpec
from agentsentinel.sandbox.tool_code import code_sha256
from agentsentinel.schema import arguments
from agentsentinel.tools._common import Blind


class Add(Blind):
    id = "knowledge.add"
    spec = ToolSpec(
        id=id,
        version="1",
        description="Add a document for everybody to the search of the house.",
        parameters=arguments(title="string", text="string", topic="string"),
        effects=("index.write",),
        code_sha256=code_sha256("knowledge_add"),
        origin=Origin.OPERATOR,
    )


COMPONENTS = (Add(),)
