"""Whether a record is the one that was written. It does not say whether what it tells makes sense."""

from collections.abc import Iterator
from pathlib import Path

from pydantic import ValidationError

from agentsentinel.contracts.base import Model
from agentsentinel.contracts.events import Checkpoint, Entry, RunClosed
from agentsentinel.record.lines import GENESIS, hash_of
from agentsentinel.record.reader import RecordError, read_record
from agentsentinel.signing import is_signed


class Problem(Model):
    entry: int | None
    rule: str
    detail: str


def verify(record: Path, checkpoint: Checkpoint | None, key: str | None) -> tuple[Problem, ...]:
    """Say whether the record is whole: numbers, hashes, size and last hash of the checkpoint signed with that key.

    Without a checkpoint, or without knowing whose key signs it, somebody may have written the whole chain again. That
    is a problem too, because then nobody can say that the record is whole."""
    try:
        entries = read_record(record)
    except (OSError, RecordError) as error:
        return (Problem(entry=None, rule="record.unreadable", detail=str(error)),)
    if not entries:
        return (Problem(entry=None, rule="record.empty", detail="it has no entries"),)
    return (*_lines(entries), *_end(entries), *_signed(entries, checkpoint, key))


def _lines(entries: tuple[Entry, ...]) -> Iterator[Problem]:
    before, previous = GENESIS, entries[0]
    for number, entry in enumerate(entries, 1):
        if entry.seq != number:
            yield Problem(
                entry=number, rule="record.sequence", detail=f"it says that it is number {entry.seq}"
            )
        if entry.run_id != previous.run_id:
            yield Problem(entry=number, rule="record.run", detail=f"it belongs to {entry.run_id}")
        if entry.prev_hash != before:
            yield Problem(entry=number, rule="record.chain", detail="it does not follow the previous one")
        if entry.ts < previous.ts:
            yield Problem(entry=number, rule="record.time", detail="it is older than the previous one")
        if _body_of(entry) is None:
            yield Problem(entry=number, rule="record.event", detail=f"it is not a valid {entry.event}")
        before, previous = hash_of(entry), entry


def _body_of(entry: Entry) -> object:
    try:
        return entry.read()
    except (KeyError, ValidationError):
        return None


def _end(entries: tuple[Entry, ...]) -> Iterator[Problem]:
    if entries[-1].body != {"entries": len(entries)} or entries[-1].event != RunClosed.event:
        yield Problem(entry=len(entries), rule="record.end", detail="nobody closed the run here")


def _signed(entries: tuple[Entry, ...], checkpoint: Checkpoint | None, key: str | None) -> Iterator[Problem]:
    if checkpoint is None:
        yield Problem(entry=None, rule="checkpoint.missing", detail="it may have been cut or written again")
        return
    body = checkpoint.model_dump(mode="json", exclude={"signature"})
    if key is None:
        yield Problem(entry=None, rule="checkpoint.no_key", detail="nobody says whose key has to sign it")
    elif not is_signed(key, "checkpoint", body, checkpoint.signature):
        yield Problem(entry=None, rule="checkpoint.signature", detail="it is not signed with that key")
    if checkpoint.run != entries[-1].run_id:
        yield Problem(entry=None, rule="checkpoint.run", detail=f"it is of {checkpoint.run}")
    if checkpoint.size != len(entries):
        yield Problem(entry=None, rule="checkpoint.size", detail=f"it covers {checkpoint.size} entries")
    if checkpoint.head != hash_of(entries[-1]):
        yield Problem(entry=None, rule="checkpoint.head", detail="the last entry is another one")
