"""Ed25519 signatures over our own documents. derive.py says where the keys of the simulated parties come from.

It stands apart from authority/ because the evaluator, which may not use the code that protects, also has to check the
signature of a checkpoint.
"""

import base64

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey

from agentsentinel.canonical import Json, signed_bytes


def public_key(seed: bytes) -> str:
    return _text(Ed25519PrivateKey.from_private_bytes(seed).public_key().public_bytes_raw())


def sign(seed: bytes, kind: str, body: Json) -> str:
    return _text(Ed25519PrivateKey.from_private_bytes(seed).sign(signed_bytes(kind, body)))


def is_signed(key: str, kind: str, body: Json, signature: str) -> bool:
    try:
        Ed25519PublicKey.from_public_bytes(_raw(key)).verify(_raw(signature), signed_bytes(kind, body))
    except (InvalidSignature, ValueError):
        return False
    return True


def _text(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()


def _raw(text: str) -> bytes:
    raw = base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))
    if _text(raw) != text:  # the decoder skips what it does not know, and one signature would have many forms
        raise ValueError("not written as we write it")
    return raw
