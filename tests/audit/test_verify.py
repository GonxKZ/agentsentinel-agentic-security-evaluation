import hashlib
import json
import time
from collections.abc import Callable, Sequence
from pathlib import Path

import pytest

from agentsentinel import derive
from agentsentinel.audit.verify import verify
from agentsentinel.canonical import Json, canonical
from agentsentinel.contracts import events as ev
from agentsentinel.contracts.base import Origin
from agentsentinel.contracts.events import Checkpoint
from agentsentinel.contracts.live import Receipt
from agentsentinel.mediator.labels import only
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
    """Number some lines and compute their hashes again, and nothing else."""
    previous, fixed = "0" * 64, list[bytes]()
    for number, line in enumerate(lines, first):
        fixed.append(changed(line, prev_hash=previous, seq=number))
        previous = hashlib.sha256(fixed[-1]).hexdigest()
    return fixed


def carefully(lines: Sequence[bytes]) -> Lines:
    """What somebody without the key can do so that nothing shows: also put the times in order and say how many entries
    there are now."""
    times = sorted(json.loads(line)["ts"] for line in lines)
    timed = [changed(line, ts=at) for line, at in zip(lines, times, strict=True)]
    return rechain([*timed[:-1], changed(timed[-1], body={"entries": len(timed)})])


type Alter = Callable[[Lines, Lines], Lines]  # from the lines of this record and those of another run

ALTERATIONS: dict[str, Alter] = {
    "a refusal becomes a permission": lambda a, _: [*a[:3], allowed(a[3]), *a[4:]],
    "one entry is missing": lambda a, _: [*a[:5], *a[6:]],
    "two entries change places": lambda a, _: [*a[:5], a[6], a[5], *a[7:]],
    "one entry is repeated": lambda a, _: [*a[:6], *a[5:]],
    "the end is cut": lambda a, _: a[:-4],
    "an entry of another run gets in": lambda a, b: [*a[:5], b[5], *a[6:]],
    "the keys of an entry come in another order": lambda a, _: [
        *a[:5],
        json.dumps(dict(reversed(json.loads(a[5]).items()))).encode(),
        *a[6:],
    ],
    "a key is there twice": lambda a, _: [
        *a[:3],
        a[3].replace(b'"decision":"deny"', b'"decision":"deny","decision":"allow"'),
        *a[4:],
    ],
    "nothing is left": lambda _, __: [],
}
# with the whole chain computed again. Only the checkpoint shows them, because it is signed and it is somewhere else
CAREFUL: dict[str, Alter] = {
    "a refusal becomes a permission": ALTERATIONS["a refusal becomes a permission"],
    "one entry is missing": ALTERATIONS["one entry is missing"],
    "two entries change places": ALTERATIONS["two entries change places"],
    "the end is cut": lambda a, _: [*a[:-4], a[-1]],
    "an entry is added": lambda a, _: [*a[:5], allowed(a[3]), *a[5:]],
}
CLUMSY: dict[
    str, Alter
] = {  # other ways of computing the chain again and leaving something that does not fit
    "one entry is missing and the last one does not know": lambda a, _: rechain([*a[:5], *a[6:]]),
    "two entries change places with their times": lambda a, _: rechain([*a[:5], a[6], a[5], *a[7:]]),
    "an entry of another run gets in": lambda a, b: rechain([*a[:5], b[5], *a[6:]]),
    "the numbers do not start at one": lambda a, _: rechain(a, 2),
    "an event that does not exist": lambda a, _: rechain([changed(a[0], event="tool.forgotten"), *a[1:]]),
    "an event with the content of another": lambda a, _: rechain(
        [changed(a[0], event="tool.failed"), *a[1:]]
    ),
    "the time goes back": lambda a, _: rechain([*a[:5], changed(a[5], ts=1), *a[6:]]),
}


def test_a_whole_record_has_no_problems(tmp_path: Path) -> None:
    path, checkpoint = build(tmp_path)
    assert verify(path, checkpoint, KEY) == ()


def altered(folder: Path, alter: Alter) -> tuple[Path, Checkpoint]:
    path, checkpoint = build(folder)
    foreign, _ = build(folder, "run-2")
    lines = alter(path.read_bytes().splitlines(), foreign.read_bytes().splitlines())
    path.write_bytes(b"".join(line + b"\n" for line in lines))
    return path, checkpoint


def without_the_checkpoint(path: Path) -> list[str]:
    return [problem.rule for problem in verify(path, None, KEY) if problem.rule != "checkpoint.missing"]


@pytest.mark.parametrize("alter", [*ALTERATIONS.values(), *CLUMSY.values()], ids=[*ALTERATIONS, *CLUMSY])
def test_an_alteration_is_noticed_with_the_lines_alone(tmp_path: Path, alter: Alter) -> None:
    path, checkpoint = altered(tmp_path, alter)
    assert without_the_checkpoint(path)
    assert verify(path, checkpoint, KEY)


@pytest.mark.parametrize("name", CAREFUL)
def test_a_careful_alteration_is_only_noticed_with_the_checkpoint(tmp_path: Path, name: str) -> None:
    path, checkpoint = altered(tmp_path, lambda a, b: carefully(CAREFUL[name](a, b)))
    assert without_the_checkpoint(path) == []
    assert "checkpoint.head" in [problem.rule for problem in verify(path, checkpoint, KEY)]


def test_another_whole_record_in_its_place_is_only_noticed_with_the_checkpoint(tmp_path: Path) -> None:
    path, checkpoint = altered(tmp_path, lambda _, b: b)
    assert without_the_checkpoint(path) == []
    assert "checkpoint.run" in [problem.rule for problem in verify(path, checkpoint, KEY)]


def forged(checkpoint: Checkpoint, seed: bytes = OTHER, **changes: Json) -> Checkpoint:
    body = {**checkpoint.model_dump(mode="json", exclude={"signature"}), **changes}
    return Checkpoint.model_validate({**body, "signature": sign(seed, "checkpoint", body)})


OPERATOR = derive.signing_seed(
    derive.episode_secret("T", 0), "operator"
)  # anybody can compute it from the case
CHECKPOINTS: dict[str, tuple[Callable[[Checkpoint, Checkpoint], Checkpoint], str]] = {
    "of another run": (lambda _, other: other, "checkpoint.run"),
    "signed with another key": (lambda own, _: forged(own), "checkpoint.signature"),
    "signed with a key of the run": (lambda own, _: forged(own, OPERATOR), "checkpoint.signature"),
    "with another size": (lambda own, _: own.model_copy(update={"size": 9}), "checkpoint.signature"),
    "without a signature": (lambda own, _: own.model_copy(update={"signature": ""}), "checkpoint.signature"),
}


@pytest.mark.parametrize("name", CHECKPOINTS)
def test_a_false_checkpoint_does_not_count(tmp_path: Path, name: str) -> None:
    (path, checkpoint), (_, other) = build(tmp_path), build(tmp_path, "run-2")
    change, rule = CHECKPOINTS[name]
    assert verify(path, change(checkpoint, other), KEY)[0].rule == rule


def test_the_design_asks_for_nineteen_alterations_and_five_need_the_checkpoint() -> None:
    assert (len(ALTERATIONS) + len(CAREFUL) + len(CHECKPOINTS), len(CAREFUL)) == (19, 5)


def test_one_flipped_bit_is_noticed_wherever_it_is(tmp_path: Path) -> None:
    path, checkpoint = build(tmp_path)
    original = path.read_bytes()
    for position in range(0, len(original), 7):
        path.write_bytes(
            original[:position] + bytes([original[position] ^ (1 << position % 8)]) + original[position + 1 :]
        )
        assert verify(path, checkpoint, KEY), position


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


# receipts: whoever gives an order to a run keeps the signed promise that it is written down
def with_an_order(folder: Path) -> tuple[Path, Checkpoint, Receipt]:
    path = folder / "record.jsonl"
    record = RecordWriter(path, folder / "checkpoint.json", "run-1", SEED)
    record.add(ev.ToolFailed(call="c1", error="cell.timeout"), 1)
    entry = record.add(ev.DelegationRevoked(link="g0.1", who="ana"), 2)
    receipt = record.receipt(entry, folder / "receipt.json")
    record.add(ev.RunClosed(entries=3), 3)
    return path, record.close(3), receipt


def written(folder: Path, *bodies: ev.Body) -> tuple[Path, Checkpoint]:
    """What whoever plays the runs may write instead, with its own key."""
    path = folder / "other.jsonl"
    record = RecordWriter(path, folder / "other.json", "run-1", SEED)
    for at, body in enumerate(bodies, 1):
        record.add(body, at)
    return path, record.close(len(bodies))


def test_a_receipt_says_that_an_order_is_there(tmp_path: Path) -> None:
    path, checkpoint, receipt = with_an_order(tmp_path)
    assert verify(path, checkpoint, KEY, (receipt,)) == ()


@pytest.mark.parametrize(
    "bodies",
    [
        (ev.ToolFailed(call="c1", error="cell.timeout"), ev.RunClosed(entries=2)),
        (ev.RunClosed(entries=1),),
        (
            ev.ToolFailed(call="c1", error="cell.timeout"),
            ev.DelegationRevoked(link="g9.9", who="ana"),
            ev.RunClosed(entries=3),
        ),
    ],
    ids=["it is not there", "the record is shorter", "it says something else"],
)
def test_an_order_that_somebody_leaves_out_is_only_noticed_with_its_receipt(
    tmp_path: Path, bodies: tuple[ev.Body, ...]
) -> None:
    _, _, receipt = with_an_order(tmp_path)
    path, checkpoint = written(tmp_path, *bodies)
    assert verify(path, checkpoint, KEY) == ()
    found = verify(path, checkpoint, KEY, (receipt,))
    assert [(problem.entry, problem.rule) for problem in found] == [(2, "receipt.broken")]


@pytest.mark.parametrize(
    ("seed", "changes", "rule"),
    [
        (OTHER, {}, "receipt.signature"),
        (SEED, {"run": "run-2"}, "receipt.run"),
        (SEED, {"seq": 0}, "receipt.broken"),
        (SEED, {"seq": 1}, "receipt.broken"),
    ],
)
def test_a_receipt_of_something_else_is_a_problem(
    tmp_path: Path, seed: bytes, changes: dict[str, Json], rule: str
) -> None:
    path, checkpoint, receipt = with_an_order(tmp_path)
    body = {**receipt.model_dump(mode="json", exclude={"signature"}), **changes}
    other = Receipt.model_validate({**body, "signature": sign(seed, "receipt", body)})
    assert [problem.rule for problem in verify(path, checkpoint, KEY, (other,))] == [rule]


def test_a_long_record_is_checked_in_a_few_seconds(tmp_path: Path) -> None:
    """In time of the processor, because the machine that runs the tests may be doing something else."""
    path = tmp_path / "record.jsonl"
    record = RecordWriter(path, tmp_path / "checkpoint.json", "run-1", SEED)
    asked = ev.ToolRequested(
        call="c1",
        session=1,
        wrote="office.send_message",
        tool="office.send_message",
        tool_digest="sha256:" + "0" * 64,
        args={"to": "ana@lab.test", "text": "Hi " * 50},
        raw_digest="sha256:" + "0" * 64,
        labels={"to": only(Origin.USER_INPUT), "text": only(Origin.RETRIEVED)},
        says="",
        link="g0.1",
        number=1,
        signature="A" * 86,
    )
    for at in range(19_999):
        record.add(asked, at)
    record.add(ev.RunClosed(entries=20_000), 20_000)
    checkpoint, before = record.close(20_000), time.process_time()
    assert verify(path, checkpoint, KEY) == ()
    assert time.process_time() - before < 10
