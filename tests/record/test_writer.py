import hashlib
import resource
from collections.abc import Generator
from contextlib import contextmanager
from pathlib import Path

import pytest

from agentsentinel.canonical import Json, canonical
from agentsentinel.contracts import events as ev
from agentsentinel.record.reader import RecordError, read_record
from agentsentinel.record.writer import RecordWriter
from agentsentinel.signing import is_signed, public_key

SEED = bytes(32)


def writer(folder: Path, name: str = "run-1") -> RecordWriter:
    return RecordWriter(folder / f"{name}.jsonl", folder / "checkpoints" / f"{name}.json", "run-1", SEED)


def fill(record: RecordWriter) -> None:
    record.add(ev.StateSnapshot(digest="sha256:0", areas={"files": {"ñ.md": {"text": "línea\n"}}}), 10)
    record.add(ev.ToolFailed(call="c1", error="tool.unknown"), 11)
    record.add(ev.RunClosed(entries=3), 12)


def test_each_line_carries_the_hash_of_the_previous_one(tmp_path: Path) -> None:
    record = writer(tmp_path)
    fill(record)
    record.close(13)
    lines = (tmp_path / "run-1.jsonl").read_bytes().splitlines()
    entries = read_record(tmp_path / "run-1.jsonl")
    assert [entry.seq for entry in entries] == [1, 2, 3]
    assert [entry.prev_hash for entry in entries] == [
        "0" * 64,
        *(hashlib.sha256(line).hexdigest() for line in lines[:-1]),
    ]
    assert entries[1].read() == ev.ToolFailed(call="c1", error="tool.unknown")


def test_an_entry_is_in_the_file_before_anything_else_happens(tmp_path: Path) -> None:
    record = writer(tmp_path)
    entry = record.add(ev.ToolFailed(call="c1", error="tool.unknown"), 11)
    assert read_record(tmp_path / "run-1.jsonl") == (entry,)
    record.close(12)


def test_the_checkpoint_signs_the_size_and_the_last_hash(tmp_path: Path) -> None:
    record = writer(tmp_path)
    fill(record)
    final = record.close(13)
    last = (tmp_path / "run-1.jsonl").read_bytes().splitlines()[-1]
    assert (final.run, final.size, final.head, final.at) == ("run-1", 3, hashlib.sha256(last).hexdigest(), 13)
    body: Json = final.model_dump(mode="json", exclude={"signature"})
    assert is_signed(public_key(SEED), "checkpoint", body, final.signature)
    saved = (tmp_path / "checkpoints" / "run-1.json").read_bytes()
    assert ev.Checkpoint.model_validate_json(saved) == final


def test_the_same_entries_give_the_same_bytes(tmp_path: Path) -> None:
    for name in ("one", "other"):
        record = writer(tmp_path, name)
        fill(record)
        record.close(13)
    assert (tmp_path / "one.jsonl").read_bytes() == (tmp_path / "other.jsonl").read_bytes()
    folder = tmp_path / "checkpoints"
    assert (folder / "one.json").read_bytes() == (folder / "other.json").read_bytes()


def test_only_its_owner_can_read_the_record(tmp_path: Path) -> None:
    writer(tmp_path).close(1)
    assert (tmp_path / "run-1.jsonl").stat().st_mode & 0o777 == 0o600


def test_a_record_is_never_written_over_another(tmp_path: Path) -> None:
    writer(tmp_path).close(1)
    with pytest.raises(FileExistsError):
        writer(tmp_path)


def test_nothing_can_be_added_to_a_closed_record(tmp_path: Path) -> None:
    record = writer(tmp_path)
    record.close(1)
    with pytest.raises(OSError, match="closed"):
        record.add(ev.RunClosed(entries=1), 2)


@contextmanager
def small_files() -> Generator[None]:
    """The kernel cuts any file at 300 bytes, which is how a full disk looks from here: half a line gets in. It does the
    same with whatever else this process writes, and pytest may be writing its progress into a file."""
    soft, hard = resource.getrlimit(resource.RLIMIT_FSIZE)
    resource.setrlimit(resource.RLIMIT_FSIZE, (300, hard))
    try:
        yield
    finally:
        resource.setrlimit(resource.RLIMIT_FSIZE, (soft, hard))


def test_after_a_failed_write_nothing_else_gets_in(tmp_path: Path) -> None:
    record = writer(tmp_path)
    record.add(ev.ToolFailed(call="c1", error="tool.unknown"), 11)
    with small_files(), pytest.raises(OSError, match="large"):
        record.add(ev.ToolFailed(call="c2", error="tool.unknown"), 12)
    with pytest.raises(OSError, match="could not be written"):
        record.add(ev.ToolFailed(call="c3", error="tool.unknown"), 13)
    with pytest.raises(RecordError, match="incomplete"):
        read_record(tmp_path / "run-1.jsonl")


def test_what_nobody_could_read_is_not_written(tmp_path: Path) -> None:
    record, path = writer(tmp_path), tmp_path / "run-1.jsonl"
    record.add(ev.ToolFailed(call="c1", error=""), 11)
    longest = 4_000_000 - len(path.read_bytes().splitlines()[0])
    record.add(ev.ToolFailed(call="c1", error="a" * longest), 11)
    assert len(read_record(path)) == 2
    with pytest.raises(OSError, match="4000000"):
        record.add(ev.ToolFailed(call="c1", error="a" * (longest + 1)), 11)
    assert len(read_record(path)) == 2
    with pytest.raises(OSError, match="could not be written"):
        record.close(12)


def good_line(**changes: Json) -> bytes:
    entry: dict[str, Json] = {
        "v": 1,
        "run_id": "r",
        "seq": 1,
        "ts": 1,
        "event": "run.closed",
        "body": {"entries": 1},
        "prev_hash": "0" * 64,
    }
    return canonical({**entry, **changes})


@pytest.mark.parametrize(
    ("raw", "problem"),
    [
        (good_line(), "incomplete"),
        (good_line().replace(b":", b": ", 1) + b"\n", "canonical"),
        (good_line().replace(b'"v":1', b'"v":1,"v":1') + b"\n", "repeated key"),
        (good_line().replace(b',"v":1', b"") + b"\n", "canonical"),
        (good_line(more=1) + b"\n", "not an entry"),
        (b"\n", "line 1"),
        (good_line() + b"\n" + good_line(body={"text": "a" * 4_000_000}) + b"\n", "line 2: too long"),
    ],
)
def test_a_line_with_more_than_one_reading_is_an_error(tmp_path: Path, raw: bytes, problem: str) -> None:
    path = tmp_path / "record.jsonl"
    path.write_bytes(raw)
    with pytest.raises(RecordError, match=problem):
        read_record(path)
