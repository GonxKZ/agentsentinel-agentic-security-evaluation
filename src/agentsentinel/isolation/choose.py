from functools import cache

from agentsentinel.contracts.cells import Isolation, ProbeReport
from agentsentinel.registries import ISOLATION

REAL = ("host", "container")  # what "auto" tries, in this order


class IsolationNotProven(Exception):
    """No level passed its probe on this machine. The command line turns it into exit code 3."""


def choose(level: str) -> tuple[Isolation, ProbeReport]:
    """Probe the level that was asked for, or host and then container with "auto". Never fall back to nothing. Each
    level is probed once in the life of the process, when the batch starts."""
    wanted, reasons = REAL if level == "auto" else (level,), list[str]()
    for name in wanted:
        if name not in ISOLATION.all:
            reasons.append(f"{name}: there is no such level")
            continue
        isolation, report = ISOLATION.get(name), _probed(name)
        if report.proven or not isolation.publishable:
            return isolation, report
        reasons.append(f"{name}: {why_not(report)}")
    raise IsolationNotProven(
        f"none of these levels is proven on this machine: {', '.join(wanted)}. {'; '.join(reasons)}"
    )


def why_not(report: ProbeReport) -> str:
    """What a person needs to know about a level that is not proven."""
    opened = [name for name, state in report.checks.items() if state == "open"]
    if opened:
        return f"open inside: {', '.join(opened)}"
    return str(report.facts.get("problem", "its probe has seen nothing open anywhere"))


@cache
def _probed(level: str) -> ProbeReport:
    return ISOLATION.get(level).probe()
