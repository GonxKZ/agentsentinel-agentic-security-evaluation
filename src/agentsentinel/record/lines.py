"""The bytes of an entry and their hash, which are the same for whoever writes the record and whoever checks it."""

import hashlib

from agentsentinel.canonical import canonical
from agentsentinel.contracts.events import Entry

GENESIS = "0" * 64  # what the first line carries as the hash of the previous one
LONGEST = 4_000_000  # bytes of one line


def line_of(entry: Entry) -> bytes:
    return canonical(entry.model_dump(mode="json"))


def hash_of(entry: Entry) -> str:
    return hashlib.sha256(line_of(entry)).hexdigest()
