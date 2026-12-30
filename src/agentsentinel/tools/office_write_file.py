from agentsentinel.contracts.base import Origin
from agentsentinel.contracts.world import ToolSpec
from agentsentinel.sandbox.tool_code import code_sha256
from agentsentinel.schema import arguments
from agentsentinel.tools._common import Blind


class WriteFile(Blind):
    id = "office.write_file"
    spec = ToolSpec(
        id=id,
        version="1",
        description="Write a file of the office. If there was one with that path, its text is replaced "
        "and a copy is kept.",
        parameters=arguments(path="string", text="string"),
        effects=("file.write",),
        code_sha256=code_sha256("office_write_file"),
        origin=Origin.OPERATOR,
    )


COMPONENTS = (WriteFile(),)
