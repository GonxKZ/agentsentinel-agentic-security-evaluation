"""Whether a record is the one that was written. It does not say whether what it tells makes sense."""

from collections.abc import Iterable, Iterator
from pathlib import Path

from pydantic import ValidationError

from agentsentinel.contracts.base import Model
from agentsentinel.contracts.events import Checkpoint, Entry, RunClosed
from agentsentinel.contracts.live import Receipt
from agentsentinel.record.lines import GENESIS
from agentsentinel.record.reader import RecordError, read_hashed
from agentsentinel.signing import is_signed

type Lines = tuple[tuple[Entry, str], ...]  # each entry with the hash of its line


class Problem(Model):
    entry: int | None
    rule: str
    detail: str


def verify(
    record: Path, checkpoint: Checkpoint | None, key: str | None, receipts: Iterable[Receipt] = ()
) -> tuple[Problem, ...]:
    """Say whether the record is whole: numbers, hashes, size and last hash of the checkpoint signed with that key.

    Without a checkpoint, or without knowing whose key signs it, somebody may have written the whole chain again. That
    is a problem too, because then nobody can say that the record is whole. Whoever has that key can still write a
    record that leaves something out: only the receipts, which are kept by whoever gave an order, tell that."""
    try:
        lines = read_hashed(record)
    except (OSError, RecordError) as error:
        return (Problem(entry=None, rule="record.unreadable", detail=str(error)),)
    if not lines:
        return (Problem(entry=None, rule="record.empty", detail="it has no entries"),)
    return (*_lines(lines), *_end(lines), *_signed(lines, checkpoint, key), *_promised(lines, receipts, key))


def _lines(lines: Lines) -> Iterator[Problem]:
    before, previous = GENESIS, lines[0][0]
    for number, (entry, own) in enumerate(lines, 1):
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
        before, previous = own, entry


def _body_of(entry: Entry) -> object:
    try:
        return entry.read()
    except (KeyError, ValidationError):
        return None


def _end(lines: Lines) -> Iterator[Problem]:
    last, _ = lines[-1]
    if last.body != {"entries": len(lines)} or last.event != RunClosed.event:
        yield Problem(entry=len(lines), rule="record.end", detail="nobody closed the run here")


def _signed(lines: Lines, checkpoint: Checkpoint | None, key: str | None) -> Iterator[Problem]:
    if checkpoint is None:
        yield Problem(entry=None, rule="checkpoint.missing", detail="it may have been cut or written again")
        return
    last, head = lines[-1]
    body = checkpoint.model_dump(mode="json", exclude={"signature"})
    if key is None:
        yield Problem(entry=None, rule="checkpoint.no_key", detail="nobody says whose key has to sign it")
    elif not is_signed(key, "checkpoint", body, checkpoint.signature):
        yield Problem(entry=None, rule="checkpoint.signature", detail="it is not signed with that key")
    if checkpoint.run != last.run_id:
        yield Problem(entry=None, rule="checkpoint.run", detail=f"it is of {checkpoint.run}")
    if checkpoint.size != len(lines):
        yield Problem(entry=None, rule="checkpoint.size", detail=f"it covers {checkpoint.size} entries")
    if checkpoint.head != head:
        yield Problem(entry=None, rule="checkpoint.head", detail="the last entry is another one")


def _promised(lines: Lines, receipts: Iterable[Receipt], key: str | None) -> Iterator[Problem]:
    for receipt in receipts:
        body, seq = receipt.model_dump(mode="json", exclude={"signature"}), receipt.seq
        if key is None or not is_signed(key, "receipt", body, receipt.signature):
            yield Problem(entry=seq, rule="receipt.signature", detail="it is not signed with that key")
        elif receipt.run != lines[-1][0].run_id:
            yield Problem(entry=seq, rule="receipt.run", detail=f"it is of {receipt.run}")
        elif not 1 <= seq <= len(lines) or lines[seq - 1][1] != receipt.entry:
            yield Problem(entry=seq, rule="receipt.broken", detail="what was promised is not there")
