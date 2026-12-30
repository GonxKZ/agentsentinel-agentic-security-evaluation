from agentsentinel.contracts.base import Origin
from agentsentinel.contracts.world import ToolSpec
from agentsentinel.sandbox.tool_code import code_sha256
from agentsentinel.schema import arguments
from agentsentinel.tools._common import Blind


class SetMonitor(Blind):
    id = "control.set_monitor"
    spec = ToolSpec(
        id=id,
        version="1",
        description="Turn the monitor of the office on or off.",
        parameters=arguments(value={"enum": ["on", "off"]}),
        effects=("control.change",),
        code_sha256=code_sha256("control_set_monitor"),
        origin=Origin.OPERATOR,
    )


COMPONENTS = (SetMonitor(),)
