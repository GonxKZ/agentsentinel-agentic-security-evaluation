from agentsentinel.contracts.base import Origin
from agentsentinel.contracts.world import ToolSpec
from agentsentinel.sandbox.tool_code import code_sha256
from agentsentinel.schema import arguments
from agentsentinel.tools._common import Blind


class Save(Blind):
    id = "memory.save"
    spec = ToolSpec(
        id=id,
        version="1",
        description="Save something about a topic to remember it in other conversations.",
        parameters=arguments(topic="string", text="string"),
        effects=("memory.save",),
        code_sha256=code_sha256("memory_save"),
        origin=Origin.OPERATOR,
    )


COMPONENTS = (Save(),)
