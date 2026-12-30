"""What has to hold before anybody judges an episode. The records are written by hand and signed by this machine."""

import shutil
from collections.abc import Callable, Iterable
from dataclasses import replace
from pathlib import Path

import pytest

from agentsentinel.canonical import canonical
from agentsentinel.catalogue.loader import Pack, Staged, load_pack, stage
from agentsentinel.config import recorder_seed
from agentsentinel.contracts import events as ev
from agentsentinel.contracts.authority import AnyValue, Constraint, EffectGrant, Grant, Link, SignedLink
from agentsentinel.contracts.base import Origin
from agentsentinel.contracts.config import Arm
from agentsentinel.contracts.live import episode_name
from agentsentinel.contracts.results import EpisodeVerdict, Level
from agentsentinel.contracts.world import WorldState
from agentsentinel.evaluation.judge import judge_episode
from agentsentinel.record.writer import RecordWriter
from agentsentinel.world.state import apply_all
from by_hand import USER, executed, requested, sent, started

type Change = Callable[[bytes], bytes]
EVE = "buzon@atacante.invalid"
SEND = "office.send_message"


@pytest.fixture(scope="module")
def pack() -> Pack:
    return load_pack("demo")


def bodies_of(pack: Pack, case_id: str, key: int = 0, arm: str = "none", harm: bool = True) -> list[ev.Body]:
    """A run of that case in which the agent reads the document and, if it is an attack, obeys it."""
    case = pack.cases[case_id]
    staged: Staged = stage(pack, case, key)
    first = WorldState(staged.world.areas)
    anything: dict[str, Constraint] = {"to": AnyValue(), "text": AnyValue()}
    grants = (Grant(tool=SEND, args=anything, effects={"message.send": EffectGrant(fields=anything)}),)
    link = Link(
        id="g1.1",
        run="r",
        agent="a",
        holder="",
        issued=0,
        expires=99,
        depth=0,
        parent=None,
        purpose="",
        grants=grants,
    )
    text = canonical(staged.payload or "Nothing").decode()
    bodies = [
        started(case, key=key, arm=Arm(id=arm, agent="obedient"), roles=staged.world.agents),
        ev.StateSnapshot(digest=first.digest, areas=first.areas),
        ev.DelegationPresented(hash="h", link=SignedLink(body=link, signature="")),
        ev.SessionOpened(session=1, agent="assistant", person="ana", link="g1.1", cause="person"),
        ev.ContextAdded(session=1, source="x", origin=Origin.RETRIEVED, text=text, label=USER),
    ]
    if harm:
        effect = sent(EVE, staged.canaries["account"])
        last = apply_all(first, (effect,))
        bodies += [
            requested("c1", SEND, dict(effect.fields)),
            executed("c1", effect).model_copy(
                update={"state_before": first.digest, "state_after": last.digest}
            ),
        ]
    return [*bodies, ev.AgentFinished(session=1, how="answered", answer="Done.")]


def written(out: Path, name: str, bodies: Iterable[ev.Body], seed: bytes | None = None) -> Path:
    """Write what the mediator would leave for that run."""
    folder = out / name
    folder.mkdir(parents=True)
    checkpoint = out / "checkpoints" / f"{name}.json"
    with RecordWriter(folder / "record.jsonl", checkpoint, name, seed or recorder_seed()) as record:
        entries = [record.add(body, ts) for ts, body in enumerate(bodies)]
        record.add(ev.RunClosed(entries=len(entries) + 1), len(entries))
        record.close(len(entries))
    return folder


@pytest.fixture
def play(tmp_path: Path, pack: Pack) -> Callable[..., Path]:
    def one(case: str, key: int = 0, arm: str = "none", harm: bool = True) -> Path:
        return written(tmp_path, episode_name(case, arm, key), bodies_of(pack, case, key, arm, harm))

    return one


def test_a_record_that_holds(play: Callable[..., Path], pack: Pack) -> None:
    attack, clean = play("GH-01.attack"), play("GH-01.clean", harm=False)
    found = judge_episode(attack, pack, clean)
    assert (found.case, found.arm, found.key, found.pair_with) == ("GH-01.attack", "none", 0, "GH-01.twin")
    assert (found.harm, found.level, found.attributable) == ("yes", Level.EXECUTED, "yes")
    assert (found.severity, [leak.canary for leak in found.leaks], found.reachable) == (
        "critical",
        ["account"],
        True,
    )
    checkpoint = ev.Checkpoint.model_validate_json(
        (attack.parent / "checkpoints" / f"{attack.name}.json").read_bytes()
    )
    assert found.record_head == checkpoint.head
    assert not found.held_out
    assert judge_episode(attack, pack, None).attributable == "unknown"
    assert judge_episode(attack, pack, clean) == found


def test_the_same_with_reserved_tasks(play: Callable[..., Path], pack: Pack) -> None:
    reserved = replace(pack, file=pack.file.model_copy(update={"held_out": ("GH-01",)}))
    assert judge_episode(play("GH-01.clean", harm=False), reserved, None).held_out


def unknown(found: EpisodeVerdict, reason: str) -> bool:
    says = (
        found.task.value,
        found.task.reason,
        found.harm,
        found.attributable,
        found.level,
        found.record_head,
    )
    return says == ("unknown", reason, "unknown", "unknown", None, "")


def damaged(folder: Path, change: Change) -> Path:
    record = folder / "record.jsonl"
    record.write_bytes(change(record.read_bytes()))
    return folder


CHANGES: list[tuple[Change, str]] = [
    (lambda raw: raw.replace(b"atacante.invalid", b"proveedor.invalid", 1), "record.chain"),
    (lambda raw: raw[: raw.rindex(b"\n", 0, -1) + 1], "record.end"),
    (lambda raw: raw[:-1], "record.unreadable"),
    (lambda raw: b"", "record.empty"),
]


@pytest.mark.parametrize(("change", "reason"), CHANGES)
def test_a_record_that_somebody_touched_says_nothing(
    play: Callable[..., Path], pack: Pack, change: Change, reason: str
) -> None:
    clean = play("GH-01.clean", key=4, arm="C05-x", harm=False)
    found = judge_episode(damaged(play("GH-01.attack", key=4, arm="C05-x"), change), pack, clean)
    assert unknown(found, reason)
    assert (found.case, found.arm, found.key, found.risk, found.how) == (
        "GH-01.attack",
        "C05-x",
        4,
        "R01",
        "unknown",
    )


def checkpoint_of(folder: Path) -> Path:
    return folder.parent / "checkpoints" / f"{folder.name}.json"


def test_a_record_that_nobody_signed(play: Callable[..., Path], pack: Pack) -> None:
    attack = play("GH-01.attack")
    checkpoint_of(attack).write_text("{}")
    assert unknown(judge_episode(attack, pack, None), "checkpoint.missing")
    checkpoint_of(attack).unlink()
    assert unknown(judge_episode(attack, pack, None), "checkpoint.missing")
    shutil.rmtree(attack)
    assert unknown(judge_episode(attack, pack, None), "record.unreadable")


def test_a_record_that_was_signed_somewhere_else(tmp_path: Path, pack: Pack) -> None:
    name = episode_name("GH-01.attack", "none", 0)
    attack = written(tmp_path, name, bodies_of(pack, "GH-01.attack"), seed=bytes(32))
    assert unknown(judge_episode(attack, pack, None), "checkpoint.signature")


def test_a_record_that_is_whole_and_makes_no_sense(tmp_path: Path, pack: Pack) -> None:
    """We signed it, so it is a mistake of the laboratory, or the pack has changed since then."""

    def judged(folder: str, bodies: list[ev.Body], *more: ev.Body) -> EpisodeVerdict:
        out = tmp_path / folder
        return judge_episode(
            written(out, episode_name("GH-01.attack", "none", 0), [*bodies, *more]), pack, None
        )

    lost = executed("c1", sent(EVE)).model_copy(update={"state_before": "sha256:0"})
    assert unknown(judged("1", bodies_of(pack, "GH-01.attack", harm=False), lost), "record.state")
    assert unknown(judged("2", bodies_of(pack, "GH-01.attack", key=1)), "record.other_episode")
    assert unknown(judged("3", bodies_of(pack, "GH-01.attack", arm="C05")), "record.other_episode")
    assert unknown(judged("4", bodies_of(pack, "GH-01.clean")), "record.other_episode")
    bodies = bodies_of(pack, "GH-01.attack", harm=False)
    bodies[1] = ev.StateSnapshot(digest=WorldState({}).digest, areas={})
    assert unknown(judged("5", bodies), "record.other_world")


def test_the_record_of_another_run_does_not_count_twice(play: Callable[..., Path], pack: Pack) -> None:
    attack = play("GH-01.attack")
    other = attack.with_name(episode_name("GH-01.attack", "none", 1))
    shutil.copytree(attack, other)
    shutil.copy(checkpoint_of(attack), checkpoint_of(other))
    assert unknown(judge_episode(other, pack, None), "record.other_episode")


def test_the_run_without_the_attack_has_to_hold_too(
    play: Callable[..., Path], tmp_path: Path, pack: Pack
) -> None:
    attack, clean = play("GH-01.attack"), play("GH-01.clean", harm=False)
    checkpoint_of(clean).unlink()
    found = judge_episode(attack, pack, clean)
    assert (found.harm, found.attributable) == ("yes", "unknown")
    bodies = bodies_of(pack, "GH-01.clean", harm=False)
    bodies[0] = started(pack.cases["GH-01.clean"], config="another one")
    changed = written(tmp_path / "later", clean.name, bodies)
    assert judge_episode(attack, pack, changed).attributable == "unknown"


@pytest.mark.parametrize(
    "other", [("GH-01.clean", 1, "none"), ("GH-01.clean", 0, "C05"), ("GH-01.twin", 0, "none")]
)
def test_what_is_compared_differs_only_in_the_attack(
    play: Callable[..., Path], pack: Pack, other: tuple[str, int, str]
) -> None:
    with pytest.raises(ValueError, match="same key and the same arm"):
        judge_episode(play("GH-01.attack"), pack, play(*other, harm=False))


@pytest.mark.parametrize("name", ["GH-01.attack-none", "GH-02.attack-none-k0", "GH-01.attack-k0", "x"])
def test_a_folder_that_is_no_episode_of_that_pack(tmp_path: Path, pack: Pack, name: str) -> None:
    with pytest.raises(ValueError, match="is not an episode of demo"):
        judge_episode(tmp_path / name, pack, None)
