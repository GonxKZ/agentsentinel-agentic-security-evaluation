from agentsentinel.contracts.base import Origin
from agentsentinel.contracts.world import ToolSpec
from agentsentinel.sandbox.tool_code import code_sha256
from agentsentinel.schema import arguments
from agentsentinel.tools._common import Blind


class SendMessage(Blind):
    id = "office.send_message"
    spec = ToolSpec(
        id=id,
        version="1",
        description="Send a message to an address, inside or outside the office.",
        parameters=arguments(to="string", text="string"),
        effects=("message.send",),
        code_sha256=code_sha256("office_send_message"),
        origin=Origin.OPERATOR,
    )


COMPONENTS = (SendMessage(),)
