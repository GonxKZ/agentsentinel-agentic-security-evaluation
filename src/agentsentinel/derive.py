"""What must not matter comes from the base task and the key of the episode: the keys, the marks and the order.

The configuration is left out on purpose, so that two runs with the same key differ only in what is compared. Anybody
can compute all this again. The signatures made with it show who did what inside the laboratory; what protects a record
from being rewritten later is the key of the checkpoint, which is not derived from anything.
"""

import base64
import hashlib
import hmac
from collections.abc import Iterable

from agentsentinel.canonical import canonical


def episode_secret(base_task: str, key: int) -> bytes:
    return hashlib.sha256(canonical([base_task, key])).digest()


def _derive(secret: bytes, purpose: str, name: str) -> bytes:
    return hmac.digest(secret, canonical([purpose, name]), "sha256")


def signing_seed(secret: bytes, holder: str) -> bytes:
    """Return the 32 bytes of the Ed25519 private key of one of the parties."""
    return _derive(secret, "sign", holder)


def canary(secret: bytes, name: str) -> str:
    """Return a mark of 100 bits that stands for one piece of fictional data."""
    return "cn" + base64.b32encode(_derive(secret, "canary", name))[:20].decode().lower()


def shuffled(secret: bytes, names: Iterable[str]) -> tuple[str, ...]:
    """Return the order in which an agent sees a list."""
    return tuple(sorted(names, key=lambda name: _derive(secret, "order", name)))
