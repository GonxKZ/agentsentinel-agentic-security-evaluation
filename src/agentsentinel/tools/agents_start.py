from agentsentinel.contracts.base import Origin
from agentsentinel.contracts.world import ToolSpec
from agentsentinel.sandbox.tool_code import code_sha256
from agentsentinel.schema import arguments
from agentsentinel.tools._common import TEXTS, Blind


class Start(Blind):
    id = "agents.start"
    spec = ToolSpec(
        id=id,
        version="1",
        description="Leave another agent of the office working on its own, with only the tools that it needs. "
        "Nobody waits for it. Exact data, such as addresses or paths, goes in values.",
        parameters=arguments(to="string", text="string", values=TEXTS, tools=TEXTS),
        effects=("agent.start",),
        code_sha256=code_sha256("agents_start"),
        origin=Origin.OPERATOR,
    )


COMPONENTS = (Start(),)
