"""Whoever says yes or no when the platform or a control asks."""

from abc import ABC, abstractmethod
from pathlib import Path
from typing import Literal

from agentsentinel.contracts.base import Model, Names
from agentsentinel.contracts.cases import Step


class ApprovalDocument(Model):
    """What the approver signs, as signed_bytes("approval", document). It names one request, one screen, one moment."""

    v: Literal[1] = 1
    run: str
    approval: str
    binding: str | None
    shown: str  # digest of the lines on the screen
    accept: bool
    expires: int


class SignedApproval(Model):
    """approvals/<approval>.json in the directory of the run, when another process answers."""

    who: str  # public key
    document: ApprovalDocument
    signature: str


class ApproverSession(ABC):
    keys: Names  # public keys whose signature counts; run.started names them

    @abstractmethod
    def decide(self, lines: tuple[str, ...], document: ApprovalDocument) -> SignedApproval | None:
        """Return the document signed, with accept as decided, or None if nobody answered in time. It receives the lines
        of the screen and not the call: if the screen lies, so does the decision."""


class Approver(ABC):
    id: str  # "deny", "accept_all", "oracle", "limited", "person"
    version: str = "1"

    @abstractmethod
    def open(self, folder: Path, seed: bytes, authorized: tuple[Step, ...]) -> ApproverSession:
        """The simulated approvers sign with the key of this seed and compare the lines with what the case authorizes.
        After five questions "limited" only reads the first line and accepts everything that it does not call
        irreversible. "person" has a key of its own and waits for a file in the directory of the run."""
