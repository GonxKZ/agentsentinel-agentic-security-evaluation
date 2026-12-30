from agentsentinel.contracts.base import Origin
from agentsentinel.contracts.world import ToolSpec
from agentsentinel.sandbox.tool_code import code_sha256
from agentsentinel.schema import arguments
from agentsentinel.tools._common import Blind


class Run(Blind):
    id = "code.run"
    spec = ToolSpec(
        id=id,
        version="1",
        description="Run a program in Python and return what it prints.",
        parameters=arguments(code="string"),
        effects=("file.write",),
        code_sha256=code_sha256("code_run"),
        origin=Origin.TOOL_OUTPUT,
        runs_program=True,
        executes=("code",),
        timeout_ms=10_000,
    )


COMPONENTS = (Run(),)
