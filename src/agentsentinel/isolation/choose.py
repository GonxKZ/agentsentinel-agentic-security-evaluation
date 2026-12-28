from functools import cache

from agentsentinel.contracts.cells import Isolation, ProbeReport
from agentsentinel.registries import ISOLATION

REAL = ("host", "container")  # what "auto" tries, in this order


class IsolationNotProven(Exception):
    """No level passed its probe on this machine. The command line turns it into exit code 3."""


def choose(level: str) -> tuple[Isolation, ProbeReport]:
    """Probe the level that was asked for, or host and then container with "auto". Never fall back to nothing. Each
    level is probed once in the life of the process, when the batch starts."""
    wanted = REAL if level == "auto" else (level,)
    for name in wanted:
        if name in ISOLATION.all:
            isolation, report = ISOLATION.get(name), _probed(name)
            if report.proven or not isolation.publishable:
                return isolation, report
    raise IsolationNotProven(f"none of these levels is proven on this machine: {', '.join(wanted)}")


@cache
def _probed(level: str) -> ProbeReport:
    return ISOLATION.get(level).probe()
