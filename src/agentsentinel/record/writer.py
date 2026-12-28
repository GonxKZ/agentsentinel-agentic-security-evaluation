"""The only code that writes the record. It writes each line before the thing it tells happens."""

import os
from pathlib import Path
from types import TracebackType
from typing import Self

from agentsentinel.canonical import Json, canonical
from agentsentinel.contracts.events import Body, Checkpoint, Entry
from agentsentinel.record.lines import GENESIS, LONGEST, hash_of, line_of
from agentsentinel.signing import sign


class RecordWriter:
    """The mediator reads the clock and passes the instant, so that a decision and its entry have the same time. A write
    that fails raises OSError and leaves the record useless: half a line stays there, and nothing can go after it."""

    def __init__(self, path: Path, checkpoint: Path, run_id: str, seed: bytes) -> None:
        self._checkpoint, self._run, self._seed = checkpoint, run_id, seed
        self._size, self._head, self._problem = 0, GENESIS, ""
        self._file = os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb", buffering=0)

    def __enter__(self) -> Self:
        return self

    def __exit__(
        self, kind: type[BaseException] | None, error: BaseException | None, at: TracebackType | None
    ) -> None:
        """Leave the file. A record that nobody closed stays without its checkpoint."""
        self._end(self._problem or "the run was abandoned")

    def add(self, body: Body, at: int) -> Entry:
        entry = Entry(
            run_id=self._run,
            seq=self._size + 1,
            ts=at,
            event=body.event,
            body=body.model_dump(mode="json"),
            prev_hash=self._head,
        )
        self._write(line_of(entry))
        self._size, self._head = entry.seq, hash_of(entry)
        return entry

    def checkpoint(self, at: int) -> Checkpoint:
        """Make the disk keep what there is and sign its size and its last hash, outside the directory of the run."""
        self._usable()
        os.fsync(self._file.fileno())
        body: dict[str, Json] = {"run": self._run, "size": self._size, "head": self._head, "at": at}
        signed = {**body, "signature": sign(self._seed, "checkpoint", body)}
        self._checkpoint.parent.mkdir(parents=True, exist_ok=True)
        unfinished = self._checkpoint.with_suffix(".tmp")
        with unfinished.open("wb") as file:
            file.write(canonical(signed) + b"\n")
            file.flush()
            os.fsync(file.fileno())
        unfinished.replace(self._checkpoint)
        return Checkpoint.model_validate(signed)

    def close(self, at: int) -> Checkpoint:
        final = self.checkpoint(at)
        self._end("the record is closed")
        return final

    def _end(self, why: str) -> None:
        self._problem = why
        self._file.close()

    def _usable(self) -> None:
        if self._problem:
            raise OSError(self._problem)

    def _write(self, line: bytes) -> None:
        self._usable()
        try:
            if len(line) > LONGEST:
                raise OSError(f"an entry of more than {LONGEST} bytes, which nobody would read")
            left = line + b"\n"
            while left:  # a write may take less than it is given, for example with the disk almost full
                left = left[self._file.write(left) :]
        except OSError:
            self._end("an entry could not be written and nothing can go after it")
            raise
