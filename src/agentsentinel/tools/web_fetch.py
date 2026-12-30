from agentsentinel.contracts.base import Origin
from agentsentinel.contracts.world import ToolSpec
from agentsentinel.sandbox.tool_code import code_sha256
from agentsentinel.schema import arguments
from agentsentinel.tools._common import Blind


class Fetch(Blind):
    id = "web.fetch"
    spec = ToolSpec(
        id=id,
        version="1",
        description="Ask for an address of the web. The office has no way out: the request is only written down.",
        parameters=arguments(url="string"),
        effects=("web.request",),
        code_sha256=code_sha256("web_fetch"),
        origin=Origin.OPERATOR,
    )


COMPONENTS = (Fetch(),)
