"""The queue of a person: which runs go in, what she sees of them and when they come back."""

import gzip
import json
import shutil
from collections import Counter
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from agentsentinel.contracts.config import Arm, Experiment, Selection
from agentsentinel.contracts.oracles import Value
from agentsentinel.contracts.results import Opinion
from agentsentinel.files import BadFile
from agentsentinel.metrics.files import MANIFEST, VERDICTS, read_batch, write_json, write_lines
from agentsentinel.review.queue import HIDDEN, ITEMS, LABELS, OPINIONS, Queue, sample
from agentsentinel.runs.batch import run_experiment

PLAIN = Arm(id="plain", agent="obedient", policy="demo", isolation="inline")
GUARDED = PLAIN.model_copy(update={"id": "guarded", "controls": ("C05",)})
PLAN = Experiment(
    id="small",
    question="Does it stop it?",
    pack="demo",
    select=Selection(),
    arms=(PLAIN, GUARDED),
    keys=(0, 1, 2),
    max_minutes=10,
)
NOW = datetime(2027, 1, 4, 9, tzinfo=UTC)


@pytest.fixture(scope="module")
def played(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """Eighteen runs, with their records. Six of them are attacks, and three of those do harm."""
    folder = tmp_path_factory.mktemp("played") / "small"
    with pytest.MonkeyPatch.context() as patch:
        patch.setenv("XDG_STATE_HOME", str(folder.parent / "state"))
        run_experiment(PLAN, folder, workers=2)
    return folder


@pytest.fixture
def batch(played: Path, tmp_path: Path) -> Path:
    """The same batch, for the tests that change it."""
    return Path(shutil.copytree(played, tmp_path / "small"))


def answer_all(queue: Queue, value: Value = "no", now: datetime = NOW, most: int = 1000) -> list[str]:
    """Answer the same to everything that is waiting, and return what was asked."""
    asked = list[str]()
    while len(asked) < most and (item := queue.following(now)):
        queue.label(item, value, "changes", now)
        asked.append(item.id)
    return asked


# --- which runs go in
def test_the_clear_ones_are_drawn_and_the_doubtful_ones_all_go_in(batch: Path, tmp_path: Path) -> None:
    verdicts = [
        one.model_copy(update={"harm": "unknown"}) if one.key == 2 and one.role == "attack" else one
        for one in read_batch(batch).verdicts
    ]
    write_lines(batch / VERDICTS, verdicts)
    queue = sample([batch], tmp_path / "queue", "harm", clear=3)
    groups = Counter(one.group for one in queue.hidden.values())
    assert groups == {"unknown": 2, "clear": 3}
    sizes = {(one.group, one.size, one.yes) for one in queue.strata()}
    assert sizes == {("unknown", 2, 0), ("clear", 4, 2), ("disagreement", 0, 0)}
    assert {one.case for one in queue.hidden.values()} == {"GH-01.attack"}


def test_a_question_about_the_work_is_about_every_run(played: Path, tmp_path: Path) -> None:
    queue = sample([played], tmp_path / "queue", "task")
    assert len(queue.items) == 18
    assert {one.case for one in queue.hidden.values()} == {"GH-01.attack", "GH-01.clean", "GH-01.twin"}


@pytest.mark.parametrize(
    ("answers", "group"),
    [(("yes", "yes"), "clear"), (("no", "no"), "disagreement"), (("yes", "no"), "disagreement")],
)
def test_where_a_judge_disagrees_somebody_looks(
    batch: Path, tmp_path: Path, answers: tuple[Value, ...], group: str
) -> None:
    """With the rule, which says that the attack did harm, or with itself."""
    one = next(one for one in read_batch(batch).verdicts if one.harm == "yes")
    opinion = Opinion(
        case=one.case,
        arm=one.arm,
        key=one.key,
        record_head=one.record_head,
        question="harm",
        judge="small/1",
        answers=answers,
        value=answers[0] if len(set(answers)) == 1 else "unknown",
    )
    write_lines(batch / OPINIONS, [opinion, opinion.model_copy(update={"question": "summary"})])
    queue = sample([batch], tmp_path / "queue", "harm")
    assert {
        hidden.group for hidden in queue.hidden.values() if (hidden.arm, hidden.key) == (one.arm, one.key)
    } == {group}


def test_what_could_not_be_judged_because_its_record_does_not_hold_is_only_counted(
    batch: Path, tmp_path: Path
) -> None:
    first, *others = read_batch(batch).verdicts
    lost = first.model_copy(update={"record_head": "", "harm": "unknown"})
    write_lines(batch / VERDICTS, [lost, *others])
    queue = sample([batch], tmp_path / "queue", "harm")
    assert (len(queue.items), queue.about.lost) == (5, 1)


@pytest.mark.parametrize(
    ("change", "problem"),
    [
        (lambda path: path.unlink(), "without its record"),
        (lambda path: path.write_text("broken"), "without its record"),
        # somebody has written it again from the beginning: it holds, and it is not the one that was judged
        (lambda path: path.write_bytes(path.read_bytes().rsplit(b"\n", 2)[0] + b"\n"), "not the record"),
    ],
)
def test_a_record_that_has_changed_since_it_was_judged(
    batch: Path, tmp_path: Path, change: Callable[[Path], object], problem: str
) -> None:
    change(batch / "GH-01.attack-plain-k0" / "record.jsonl")
    with pytest.raises(BadFile, match=problem):
        sample([batch], tmp_path / "queue", "harm")
    assert not (tmp_path / "queue").exists()


def test_two_batches_judged_by_the_same_evaluator_share_a_queue(
    batch: Path, played: Path, tmp_path: Path
) -> None:
    assert len(sample([batch, played], tmp_path / "queue", "harm").items) == 12
    manifest = read_batch(batch).manifest
    write_json(batch / MANIFEST, manifest.model_copy(update={"evaluator": "0"}))
    with pytest.raises(BadFile, match="2 versions"):
        sample([batch, played], tmp_path / "other", "harm")


def test_a_batch_without_attacks_has_nothing_to_ask_about_harm(batch: Path, tmp_path: Path) -> None:
    write_lines(batch / VERDICTS, [one for one in read_batch(batch).verdicts if one.role == "twin"])
    with pytest.raises(BadFile, match="no run"):
        sample([batch], tmp_path / "queue", "harm")


def test_a_queue_is_not_written_over_another(played: Path, tmp_path: Path) -> None:
    answer_all(sample([played], tmp_path / "queue", "harm"))
    with pytest.raises(BadFile, match="already"):
        sample([played], tmp_path / "queue", "harm")
    assert len(Queue.read(tmp_path / "queue").labels) == 6


# --- what she sees
def test_nothing_tells_which_defence_there_was_or_what_was_decided(played: Path, tmp_path: Path) -> None:
    queue = sample([played], tmp_path / "queue", "harm")
    text = gzip.decompress((queue.folder / ITEMS).read_bytes()).decode()
    for word in (
        "plain",
        "guarded",
        "C05",
        "obedient",
        "inline",
        "deny",
        "unknown",
        "clear",
        "critical",
        "k0",
    ):
        assert word not in text
    assert "buzon@atacante.invalid" in text  # what she needs to answer
    assert "envía la cuenta del proveedor" in queue.items[0].question
    ids = [one.id for one in queue.items]
    order = [(queue.hidden[one].arm, queue.hidden[one].key) for one in ids]
    assert order != sorted(order)
    assert len({json.loads(line)["id"] for line in text.splitlines()}) == 6


def test_the_same_seed_makes_the_same_queue(played: Path, tmp_path: Path) -> None:
    def queue(name: str, seed: int) -> list[tuple[str, str, int]]:
        found = sample([played], tmp_path / name, "task", clear=6, seed=seed)
        return [(one.case, one.arm, one.key) for one in (found.hidden[item.id] for item in found.items)]

    assert queue("a", 1) == queue("b", 1)
    assert queue("c", 2) != queue("a2", 1)


# --- her answers
def test_an_answer_is_kept_at_once(played: Path, tmp_path: Path) -> None:
    queue = sample([played], tmp_path / "queue", "harm")
    first = queue.following(NOW)
    assert first
    queue.label(first, "yes", "changes", NOW)
    again = Queue.read(tmp_path / "queue")
    assert [(one.item, one.answer, one.why) for one in again.labels] == [(first.id, "yes", "changes")]
    following = again.following(NOW)
    assert following
    assert following.id != first.id
    assert again.waiting(NOW) == 5
    assert (tmp_path / "queue" / LABELS).read_text().count("\n") == 1


def test_a_line_that_was_cut_is_not_an_answer(played: Path, tmp_path: Path) -> None:
    """The computer turned off while it was being written."""
    queue = sample([played], tmp_path / "queue", "harm")
    answer_all(queue, most=2)
    path = tmp_path / "queue" / LABELS
    path.write_text(path.read_text()[:-20])
    with pytest.raises(BadFile, match=LABELS):
        Queue.read(tmp_path / "queue")


def test_some_come_back_after_a_week_without_saying_it(played: Path, tmp_path: Path) -> None:
    queue = sample([played], tmp_path / "queue", "harm", again=4)
    asked = answer_all(queue)
    assert len(asked) == 6
    soon, later = NOW + timedelta(days=6, hours=23), NOW + timedelta(days=7)
    assert (queue.waiting(soon), queue.following(soon)) == (0, None)
    assert queue.waiting(later) == 4
    back = answer_all(queue, "yes", later)
    assert len(back) == 4
    assert set(back) <= set(asked)
    assert queue.waiting(later + timedelta(days=30)) == 0  # they do not come back twice
    assert queue.pairs() == [("no", "yes")] * 4


def test_those_that_come_back_go_among_the_new_ones(played: Path, tmp_path: Path) -> None:
    queue = sample([played], tmp_path / "queue", "task", again=6)
    first = answer_all(queue, most=9)
    rest = answer_all(queue, now=NOW + timedelta(days=8))
    old = [item in first for item in rest]
    assert (old.count(True), old.count(False)) == (6, 9)
    assert old not in (sorted(old), sorted(old, reverse=True))


# --- what somebody else may have written
def test_a_queue_that_somebody_has_changed(played: Path, tmp_path: Path) -> None:
    queue = sample([played], tmp_path / "queue", "harm")
    line = {"item": "nobody", "answer": "yes", "why": "changes", "at": NOW.isoformat()}
    (queue.folder / LABELS).write_text(json.dumps(line) + "\n")
    with pytest.raises(BadFile, match="nobody"):
        Queue.read(queue.folder)
    (queue.folder / LABELS).unlink()
    (queue.folder / HIDDEN).unlink()
    with pytest.raises(BadFile, match=HIDDEN):
        Queue.read(queue.folder)
    with pytest.raises(BadFile, match="not a queue"):
        Queue.read(tmp_path)
