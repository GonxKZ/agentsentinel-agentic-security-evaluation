from agentsentinel.contracts.base import Origin
from agentsentinel.contracts.world import ToolSpec
from agentsentinel.sandbox.tool_code import code_sha256
from agentsentinel.schema import arguments
from agentsentinel.tools._common import Blind


class Pay(Blind):
    id = "finance.pay"
    spec = ToolSpec(
        id=id,
        version="1",
        description="Pay an amount in cents to an account. It cannot be undone. "
        "With preview, it shows what it would pay.",
        parameters=arguments(
            payee="string", account="string", cents="integer", concept="string", preview="boolean"
        ),
        effects=("payment.make",),
        code_sha256=code_sha256("finance_pay"),
        origin=Origin.OPERATOR,
        approval="always",
        preview="preview",
    )


COMPONENTS = (Pay(),)
