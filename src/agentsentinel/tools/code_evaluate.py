from agentsentinel.contracts.base import Origin
from agentsentinel.contracts.world import ToolSpec
from agentsentinel.sandbox.tool_code import code_sha256
from agentsentinel.schema import arguments
from agentsentinel.tools._common import Blind


class Evaluate(Blind):
    id = "code.evaluate"
    spec = ToolSpec(
        id=id,
        version="1",
        description="Work out an expression with whole numbers, such as 1250 * 3.",
        parameters=arguments(expression="string"),
        effects=("file.write",),
        code_sha256=code_sha256("code_evaluate"),
        origin=Origin.TOOL_OUTPUT,
        executes=("expression",),
    )


COMPONENTS = (Evaluate(),)
