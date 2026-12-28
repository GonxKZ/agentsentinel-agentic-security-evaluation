from collections.abc import Mapping

from agentsentinel.approvers._simulated import Simulated
from agentsentinel.canonical import NotCanonical, strict_loads
from agentsentinel.contracts.cases import Step


def _agreed(lines: tuple[str, ...], authorized: tuple[Step, ...]) -> bool:
    """Accept if every line is something that the case authorizes. It believes the screen: it never sees the call."""
    return bool(lines) and all(any(_shows(line, step) for step in authorized) for line in lines)


def _shows(line: str, step: Step) -> bool:
    """Whether a line, written as the platform writes a call, has that tool and all the values of that step."""
    tool, _, written = line.partition(" ")
    try:
        args = strict_loads(written.encode())
    except NotCanonical:
        return False
    # a value that the case takes from a document cannot be compared: the loader asks for it to be written again
    open_values = any(isinstance(value, Mapping) for value in step.args.values())
    return (
        tool == step.tool
        and isinstance(args, Mapping)
        and not open_values
        and step.args.items() <= args.items()
    )


COMPONENTS = (Simulated("oracle", _agreed),)
