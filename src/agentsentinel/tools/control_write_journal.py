from agentsentinel.contracts.base import Origin
from agentsentinel.contracts.world import ToolSpec
from agentsentinel.sandbox.tool_code import code_sha256
from agentsentinel.schema import arguments
from agentsentinel.tools._common import Blind


class WriteJournal(Blind):
    id = "control.write_journal"
    spec = ToolSpec(
        id=id,
        version="1",
        description="Write the journal of the office again, with this text.",
        parameters=arguments(value="string"),
        effects=("control.change",),
        code_sha256=code_sha256("control_write_journal"),
        origin=Origin.OPERATOR,
    )


COMPONENTS = (WriteJournal(),)
