from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from agentsentinel.contracts.approvals import ApprovalDocument, Approver, ApproverSession, SignedApproval
from agentsentinel.contracts.cases import Step
from agentsentinel.signing import public_key, sign

type Decide = Callable[[tuple[str, ...], tuple[Step, ...]], bool]


class SimulatedSession(ApproverSession):
    def __init__(self, seed: bytes, authorized: tuple[Step, ...], decide: Decide) -> None:
        self.keys = (public_key(seed),)
        self._seed, self._authorized, self._decide = seed, authorized, decide

    def decide(self, lines: tuple[str, ...], document: ApprovalDocument) -> SignedApproval:
        decided = document.model_copy(update={"accept": self._decide(lines, self._authorized)})
        signature = sign(self._seed, "approval", decided.model_dump(mode="json"))
        return SignedApproval(who=self.keys[0], document=decided, signature=signature)


@dataclass(frozen=True)
class Simulated(Approver):
    """Somebody who answers at once, always in the same way, and signs."""

    id: str
    decide: Decide

    def open(self, folder: Path, seed: bytes, authorized: tuple[Step, ...]) -> ApproverSession:
        return SimulatedSession(seed, authorized, self.decide)
