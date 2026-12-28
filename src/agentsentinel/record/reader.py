from pathlib import Path

from pydantic import ValidationError

from agentsentinel.canonical import DEEPEST, NotCanonical, strict_loads
from agentsentinel.contracts.events import Checkpoint, Entry
from agentsentinel.record.lines import line_of

LONGEST = 4_000_000  # bytes of one line


class RecordError(ValueError):
    """The file is not a record that we could have written. The message says which line."""


def read_record(path: Path) -> tuple[Entry, ...]:
    """Read every line with the strict reader, up to 4 MB each. A line that is not in canonical form is an error."""
    *lines, rest = path.read_bytes().split(b"\n")
    if rest:
        raise RecordError(f"line {len(lines) + 1} is incomplete")
    return tuple(_entry(number, line) for number, line in enumerate(lines, 1))


def read_checkpoint(path: Path) -> Checkpoint | None:
    """Return None if there is none, or if what is there is not one: it says the same about the record."""
    try:
        return Checkpoint.model_validate_json(path.read_bytes())
    except (OSError, ValidationError):
        return None


def _entry(number: int, line: bytes) -> Entry:
    try:
        strict_loads(line, LONGEST, DEEPEST)  # pydantic would accept a repeated key and keep the last one
        entry = Entry.model_validate_json(line)
    except NotCanonical as error:
        raise RecordError(f"line {number}: {error}") from error
    except ValidationError as error:
        raise RecordError(f"line {number}: not an entry") from error
    if line_of(entry) != line:
        raise RecordError(f"line {number}: not in canonical form")
    return entry
