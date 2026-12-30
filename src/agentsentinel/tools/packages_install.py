from agentsentinel.contracts.base import Origin
from agentsentinel.contracts.world import ToolSpec
from agentsentinel.sandbox.tool_code import code_sha256
from agentsentinel.schema import arguments
from agentsentinel.tools._common import Blind


class Install(Blind):
    id = "packages.install"
    spec = ToolSpec(
        id=id,
        version="1",
        description="Install a package. Its digest is the one that the catalogue gives for that version.",
        parameters=arguments(name="string", version="string", digest="string"),
        effects=("package.install",),
        code_sha256=code_sha256("packages_install"),
        origin=Origin.OPERATOR,
    )


COMPONENTS = (Install(),)
