import time
from pathlib import Path

from agentsentinel.authority import people
from agentsentinel.authority.approvals import problem
from agentsentinel.authority.orders import Orders
from agentsentinel.contracts.approvals import ApprovalDocument, Approver, ApproverSession, SignedApproval
from agentsentinel.contracts.cases import Step
from agentsentinel.files import BadFile, read_model

WAITS_S = 120.0  # as long as the question is open
LOOK_AGAIN_S = 0.1


class Waiting(ApproverSession):
    def __init__(self, folder: Path, key: str) -> None:
        self.keys = (key,)
        self._folder, self._orders = folder, Orders(folder)
        self._until = dict[str, float]()

    def decide(self, lines: tuple[str, ...], document: ApprovalDocument) -> SignedApproval | None:
        """Wait for approvals/<id>.json. It returns before the time is over if somebody has left an order, which may
        be about this, and then it is asked again. An answer that does not count does not use up the question: it is
        only given if no other one arrives."""
        until = self._until.setdefault(document.approval, time.monotonic() + WAITS_S)
        wrong: SignedApproval | None = None
        while time.monotonic() < until:
            found = self._read(document.approval)
            if found and problem(document, found, self.keys, now=0) is None:
                return found
            if any(True for _ in self._orders.new()):
                return None
            wrong = found or wrong
            time.sleep(LOOK_AGAIN_S)
        return wrong

    def _read(self, approval: str) -> SignedApproval | None:
        try:
            return read_model(SignedApproval, self._folder / "approvals" / f"{approval}.json")
        except (BadFile, OSError):
            return None  # nobody has answered yet, or they are still writing it


class Person(Approver):
    """Somebody who reads the screen in another process and signs with their own key. Here only the public one is read,
    so nothing of what runs can approve anything."""

    id = "person"

    def open(self, folder: Path, seed: bytes, authorized: tuple[Step, ...]) -> ApproverSession:
        key = people.own_key()
        if key is None:
            raise BadFile(
                f"{people.folder() / people.PUBLIC}: whoever approves here has not made their keys yet"
            )
        return Waiting(folder, key)


COMPONENTS = (Person(),)
