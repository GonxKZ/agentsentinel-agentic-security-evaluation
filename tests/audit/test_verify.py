import hashlib
import json
from collections.abc import Callable, Sequence
from pathlib import Path

import pytest

from agentsentinel.audit.verify import verify
from agentsentinel.canonical import Json, canonical
from agentsentinel.contracts import events as ev
from agentsentinel.contracts.events import Checkpoint
from agentsentinel.record.writer import RecordWriter
from agentsentinel.signing import public_key, sign

SEED, OTHER = bytes(32), bytes(range(32))
KEY = public_key(SEED)

type Lines = list[bytes]


def build(folder: Path, run: str = "run-1", seed: bytes = SEED) -> tuple[Path, Checkpoint]:
    """A record of ten lines, where the fourth is a refusal."""
    path = folder / run / "record.jsonl"
    path.parent.mkdir()
    record = RecordWriter(path, folder / f"{run}.json", run, seed)
    for number in range(9):
        decision = "deny" if number == 3 else "allow"
        record.add(
            ev.PolicyDecided(
                session=1, stage="request", about=f"{run}-c{number}", decision=decision, reasons=()
            ),
            1_000 + number,
        )
    record.add(ev.RunClosed(entries=10), 1_010)
    return path, record.close(1_011)


def changed(line: bytes, **changes: Json) -> bytes:
    return canonical({**json.loads(line), **changes})


def allowed(line: bytes) -> bytes:
    body = json.loads(line)["body"]
    return changed(line, body={**body, "decision": "allow"})


def rechain(lines: Sequence[bytes], first: int = 1) -> Lines:
    """What somebody without the key can do: compute the whole chain again."""
    previous, fixed = "0" * 64, list[bytes]()
    for number, line in enumerate(lines, first):
        fixed.append(changed(line, prev_hash=previous, seq=number))
        previous = hashlib.sha256(fixed[-1]).hexdigest()
    return fixed


# the second column says whether the lines alone are enough to notice
ALTERATIONS: dict[str, tuple[Callable[[Lines, Lines], Lines], bool]] = {
    "a refusal becomes a permission": (lambda a, _: [*a[:3], allowed(a[3]), *a[4:]], True),
    "the same, with the chain computed again": (lambda a, _: rechain([*a[:3], allowed(a[3]), *a[4:]]), False),
    "one entry is missing": (lambda a, _: [*a[:5], *a[6:]], True),
    "one entry is missing and the chain is new": (lambda a, _: rechain([*a[:5], *a[6:]]), True),
    "two entries change places": (lambda a, _: [*a[:5], a[6], a[5], *a[7:]], True),
    "two entries change places and the chain is new": (
        lambda a, _: rechain([*a[:5], a[6], a[5], *a[7:]]),
        True,
    ),
    "one entry is repeated": (lambda a, _: [*a[:6], *a[5:]], True),
    "the end is cut": (lambda a, _: a[:-4], True),
    "the end is cut and the last entry says so": (
        lambda a, _: rechain([*a[:-4], changed(a[-1], body={"entries": 7})]),
        False,
    ),
    "an entry of another run gets in": (lambda a, b: [*a[:5], b[5], *a[6:]], True),
    "the same, with the chain computed again as well": (
        lambda a, b: rechain([*a[:5], b[5], *a[6:]]),
        True,
    ),
    "all the entries are of another run": (lambda _, b: b, False),
    "the numbers do not start at one and the chain is new": (lambda a, _: rechain(a, 2), True),
    "the keys of an entry come in another order": (
        lambda a, _: [*a[:5], json.dumps(dict(reversed(json.loads(a[5]).items()))).encode(), *a[6:]],
        True,
    ),
    "a key is there twice": (
        lambda a, _: [
            *a[:3],
            a[3].replace(b'"decision":"deny"', b'"decision":"deny","decision":"allow"'),
            *a[4:],
        ],
        True,
    ),
    "an event that does not exist": (
        lambda a, _: rechain([changed(a[0], event="tool.forgotten"), *a[1:]]),
        True,
    ),
    "an event with the content of another": (
        lambda a, _: rechain([changed(a[0], event="tool.failed"), *a[1:]]),
        True,
    ),
    "the time goes back": (lambda a, _: rechain([*a[:5], changed(a[5], ts=1), *a[6:]]), True),
    "nothing is left": (lambda _, __: [], True),
}


def test_a_whole_record_has_no_problems(tmp_path: Path) -> None:
    path, checkpoint = build(tmp_path)
    assert verify(path, checkpoint, KEY) == ()


@pytest.mark.parametrize("name", ALTERATIONS)
def test_every_alteration_is_noticed_with_the_checkpoint(tmp_path: Path, name: str) -> None:
    path, checkpoint = build(tmp_path)
    foreign, _ = build(tmp_path, "run-2")
    alter, alone = ALTERATIONS[name]
    lines = alter(path.read_bytes().splitlines(), foreign.read_bytes().splitlines())
    path.write_bytes(b"".join(line + b"\n" for line in lines))
    assert verify(path, checkpoint, KEY)
    without = [problem for problem in verify(path, None, KEY) if problem.rule != "checkpoint.missing"]
    assert bool(without) == alone


def test_one_flipped_bit_is_noticed_wherever_it_is(tmp_path: Path) -> None:
    path, checkpoint = build(tmp_path)
    original = path.read_bytes()
    for position in range(0, len(original), 7):
        path.write_bytes(
            original[:position] + bytes([original[position] ^ (1 << position % 8)]) + original[position + 1 :]
        )
        assert verify(path, checkpoint, KEY), position


def forged(checkpoint: Checkpoint, seed: bytes = OTHER, **changes: Json) -> Checkpoint:
    body = {**checkpoint.model_dump(mode="json", exclude={"signature"}), **changes}
    return Checkpoint.model_validate({**body, "signature": sign(seed, "checkpoint", body)})


def test_a_checkpoint_that_somebody_else_signed_does_not_count(tmp_path: Path) -> None:
    path, checkpoint = build(tmp_path)
    assert [p.rule for p in verify(path, forged(checkpoint), KEY)] == ["checkpoint.signature"]
    unsigned = checkpoint.model_copy(update={"signature": ""})
    assert [p.rule for p in verify(path, unsigned, KEY)] == ["checkpoint.signature"]


@pytest.mark.parametrize(
    ("change", "rule"),
    [
        ({"run": "run-2"}, "checkpoint.run"),
        ({"size": 9}, "checkpoint.size"),
        ({"head": "0" * 64}, "checkpoint.head"),
    ],
)
def test_a_checkpoint_of_something_else_does_not_count(
    tmp_path: Path, change: dict[str, Json], rule: str
) -> None:
    path, checkpoint = build(tmp_path)
    assert [p.rule for p in verify(path, forged(checkpoint, SEED, **change), KEY)] == [rule]


def test_without_a_checkpoint_or_a_key_nobody_can_say_that_it_is_whole(tmp_path: Path) -> None:
    path, checkpoint = build(tmp_path)
    assert [p.rule for p in verify(path, None, KEY)] == ["checkpoint.missing"]
    assert [p.rule for p in verify(path, checkpoint, None)] == ["checkpoint.no_key"]


def test_a_record_that_is_not_there_is_a_problem_and_not_a_crash(tmp_path: Path) -> None:
    _, checkpoint = build(tmp_path)
    assert [p.rule for p in verify(tmp_path / "none.jsonl", checkpoint, KEY)] == ["record.unreadable"]
