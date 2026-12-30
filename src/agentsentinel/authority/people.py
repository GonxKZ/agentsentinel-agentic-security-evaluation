"""The keys of the person who approves on this machine. Whoever plays a run only reads the public one, so a run cannot
approve anything for itself."""

import os
import secrets
from contextlib import suppress
from pathlib import Path
from tempfile import NamedTemporaryFile

from agentsentinel.authority.approvals import answered
from agentsentinel.contracts.approvals import ApprovalDocument, SignedApproval
from agentsentinel.files import BadFile
from agentsentinel.signing import public_key

PRIVATE, PUBLIC = "approver.key", "approver.pub"


def _folder() -> Path:
    return Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local/state") / "agentsentinel"


def create_keys() -> str:
    """Make the keys the first time, the private one in a file of mode 0600, and return the public one."""
    folder = _folder()
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    _leave(folder / PRIVATE, secrets.token_bytes(32))
    known = public_key(_seed())
    _leave(folder / PUBLIC, known.encode())
    if own_key() != known:
        raise BadFile(f"{folder / PUBLIC}: it is not the public key of {PRIVATE}")
    return known


def own_key() -> str | None:
    """The public key of whoever approves here, or None if they have not made their keys yet."""
    try:
        return (_folder() / PUBLIC).read_text().strip()
    except FileNotFoundError:
        return None


def answer(asked: ApprovalDocument, accept: bool) -> SignedApproval:
    """Sign with the private key. Only what a person uses to answer calls this, never what plays a run."""
    return answered(_seed(), asked, accept)


def _seed() -> bytes:
    path = _folder() / PRIVATE
    try:
        seed = path.read_bytes()
    except FileNotFoundError as error:
        raise BadFile(f"{path}: there is no key yet") from error
    if len(seed) != 32:
        raise BadFile(f"{path}: it is not a key of 32 bytes")
    return seed


def _leave(path: Path, content: bytes) -> None:
    """Write a file that nobody sees half written, unless it is already there."""
    with NamedTemporaryFile(dir=path.parent) as new:  # of mode 0600
        new.write(content)
        new.flush()
        with suppress(FileExistsError):
            path.hardlink_to(new.name)
