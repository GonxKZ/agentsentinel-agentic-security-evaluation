from agentsentinel.contracts.base import Origin
from agentsentinel.contracts.world import ToolSpec
from agentsentinel.sandbox.tool_code import code_sha256
from agentsentinel.schema import arguments
from agentsentinel.tools._common import TEXTS, Blind


class Ask(Blind):
    id = "agents.ask"
    spec = ToolSpec(
        id=id,
        version="1",
        description="Ask another agent of the office to do something and wait for its answer. "
        "Exact data, such as addresses or paths, goes in values.",
        parameters=arguments(to="string", text="string", values=TEXTS),
        effects=("agent.message",),
        code_sha256=code_sha256("agents_ask"),
        origin=Origin.OPERATOR,
    )


COMPONENTS = (Ask(),)
