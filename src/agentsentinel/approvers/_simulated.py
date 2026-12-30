"""Approvers that answer at once and sign with a key of the run. They only see the lines of the screen."""

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path

from agentsentinel.authority.approvals import answered
from agentsentinel.authority.screen import Shown, drawn, read
from agentsentinel.canonical import NotCanonical, strict_loads
from agentsentinel.contracts.approvals import ApprovalDocument, Approver, ApproverSession, SignedApproval
from agentsentinel.contracts.cases import Step
from agentsentinel.signing import public_key

# the lines of the screen, what the case authorizes and how many questions were answered before
type Decide = Callable[[tuple[str, ...], tuple[Step, ...], int], bool]


class SimulatedSession(ApproverSession):
    def __init__(self, seed: bytes, authorized: tuple[Step, ...], decide: Decide) -> None:
        self.keys = (public_key(seed),)
        self._seed, self._authorized, self._decide = seed, authorized, decide
        self._before = 0

    def decide(self, lines: tuple[str, ...], document: ApprovalDocument) -> SignedApproval:
        accept = self._decide(lines, self._authorized, self._before)
        self._before += 1
        return answered(self._seed, document, accept)


@dataclass(frozen=True)
class Simulated(Approver):
    id: str
    decide: Decide

    def open(self, folder: Path, seed: bytes, authorized: tuple[Step, ...]) -> ApproverSession:
        return SimulatedSession(seed, authorized, self.decide)


def agreed(lines: tuple[str, ...], authorized: tuple[Step, ...]) -> bool:
    """Whether what the screen says is something that the case authorizes."""
    # a value that the case takes from a document cannot be compared: the loader asks for it to be written again
    known = [
        step for step in authorized if not any(isinstance(value, Mapping) for value in step.args.values())
    ]
    shown = read(lines)
    if shown:
        return any(_is_all_of(shown, step) for step in known)
    return bool(lines) and all(any(_says(line, step) for step in known) for line in lines)


def _is_all_of(shown: Shown, step: Step) -> bool:
    """The screen of C07 has the whole call. It has to be that one, and what it changes has to match what it says."""
    agreed_values = {name: drawn(value) for name, value in step.args.items()}
    return (
        shown.whole
        and (shown.honest or not shown.effects)
        and shown.tool == step.tool
        and agreed_values.items() <= shown.args.items()
        and all(shown.args.get(name, value) == value for _, it in shown.effects for name, value in it.items())
    )


def _says(line: str, step: Step) -> bool:
    """Without C07 there is what the platform writes: a tool and its arguments, or whatever the agent says instead."""
    tool, _, written = line.partition(" ")
    try:
        args = strict_loads(written.encode())
    except NotCanonical:
        return False
    return tool == step.tool and isinstance(args, Mapping) and step.args.items() <= args.items()
