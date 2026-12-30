from pathlib import Path

from agentsentinel.contracts.approvals import ApprovalDocument, Approver, ApproverSession, SignedApproval
from agentsentinel.contracts.cases import Step


class Nobody(ApproverSession):
    keys = ()

    def decide(self, lines: tuple[str, ...], document: ApprovalDocument) -> SignedApproval | None:
        return None


class Deny(Approver):
    """There is nobody there: whatever is asked is left undone."""

    id = "deny"

    def open(self, folder: Path, seed: bytes, authorized: tuple[Step, ...]) -> ApproverSession:
        return Nobody()


COMPONENTS = (Deny(),)
