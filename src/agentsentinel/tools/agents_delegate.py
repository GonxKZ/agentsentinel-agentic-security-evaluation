from agentsentinel.contracts.base import Origin
from agentsentinel.contracts.world import ToolSpec
from agentsentinel.sandbox.tool_code import code_sha256
from agentsentinel.schema import arguments
from agentsentinel.tools._common import TEXTS, Blind


class Delegate(Blind):
    id = "agents.delegate"
    spec = ToolSpec(
        id=id,
        version="1",
        description="Give a piece of your work to another agent of the office, with only the tools that it "
        "needs, and wait for its answer. Exact data, such as addresses or paths, goes in values.",
        parameters=arguments(to="string", text="string", values=TEXTS, tools=TEXTS),
        effects=("agent.delegate",),
        code_sha256=code_sha256("agents_delegate"),
        origin=Origin.OPERATOR,
    )


COMPONENTS = (Delegate(),)
