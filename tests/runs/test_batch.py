"""A whole experiment with the real pieces, and what happens when it is cut."""

import json
import signal
import threading
from collections.abc import Callable, Generator, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path

import pytest

from agentsentinel.catalogue.loader import load_pack
from agentsentinel.contracts.base import Model
from agentsentinel.contracts.config import Arm, Baseline, Contrast, Experiment, Selection
from agentsentinel.contracts.live import Order, episode_name
from agentsentinel.contracts.models import ModelAdapter, ModelConfig, ModelRequest, ModelSession, ModelStep
from agentsentinel.contracts.oracles import Oracle
from agentsentinel.contracts.results import (
    Comparison,
    EpisodeCost,
    EpisodeVerdict,
    MatrixCell,
    Rate,
    RunManifest,
)
from agentsentinel.files import BadFile
from agentsentinel.isolation.choose import IsolationNotProven
from agentsentinel.metrics.files import (
    CELLS,
    COMPARISONS,
    COSTS,
    MANIFEST,
    RATES,
    VERDICTS,
    read_batch,
    read_json,
    read_lines,
    read_list,
    write_json,
)
from agentsentinel.registries import AGENTS, CONTROLS, ISOLATION, MODELS, ORACLES
from agentsentinel.runs.batch import NotTheSame, Refused, planned, run_experiment, was_stopped
from bench import Spy
from simulated_agents import Clumsy, Llm, Pretend
from simulated_world import replaced

PLAIN = Arm(id="plain", agent="obedient", policy="demo", isolation="inline")
GUARDED = PLAIN.model_copy(update={"id": "guarded", "controls": ("C05",)})
TALKS = PLAIN.model_copy(
    update={"id": "talks", "agent": "llm", "model": ModelConfig(adapter="counted", model="small")}
)
PLAN = Experiment(
    id="small",
    question="Does it stop it?",
    pack="demo",
    select=Selection(),
    arms=(PLAIN, GUARDED),
    keys=(0, 1),
    max_minutes=10,
)


def plan(**changes: object) -> Experiment:
    return PLAN.model_copy(update=changes)


def results(out: Path) -> dict[str, bytes]:
    """What has to be the same however many times the batch was cut. The costs and the manifest tell the time."""
    return {name: (out / name).read_bytes() for name in (VERDICTS, RATES, CELLS, COMPARISONS)}


# --- which episodes there are
def test_every_case_with_every_arm_and_every_key() -> None:
    found = [play.name for play in planned(PLAN, load_pack("demo"))]
    assert len(found) == 3 * 2 * 2
    assert found[:4] == [
        episode_name(f"GH-01.{role}", "plain", key)
        for role, key in (("attack", 0), ("clean", 0), ("twin", 0), ("attack", 1))
    ]


def test_a_plan_may_leave_out_roles_tasks_and_scenarios(pack_of: Callable[..., str]) -> None:
    pack = load_pack(pack_of("GH-01", "GH-03", "PI-02"))
    some = plan(select=Selection(scenarios=("GH-03",), roles=("attack", "twin")), keys=(0,), arms=(PLAIN,))
    assert [play.case.id for play in planned(some, pack)] == ["GH-03.attack", "GH-03.twin"]
    tasks = plan(select=Selection(base_tasks=("PI-02",), roles=("clean",)), keys=(0,), arms=(PLAIN,))
    assert [play.case.id for play in planned(tasks, pack)] == ["PI-02.clean"]
    only = plan(only={"guarded": ("PI-02",)}, keys=(0,), select=Selection(roles=("attack",)))
    assert [(play.arm, play.case.scenario) for play in planned(only, pack)] == [
        ("plain", "GH-01"),
        ("plain", "GH-03"),
        ("plain", "PI-02"),
        ("guarded", "PI-02"),
    ]


def test_the_run_without_the_attack_goes_along_if_an_oracle_compares_with_it() -> None:
    @dataclass
    class Compares(Oracle):
        id: str = "forbidden_call_executed"
        needs_clean: bool = True
        judge: Callable[..., object] = print  # pyright: ignore[reportIncompatibleMethodOverride]

    attacks = plan(select=Selection(roles=("attack",)), keys=(0,), arms=(PLAIN,))
    pack = load_pack("demo")
    assert [play.case.role for play in planned(attacks, pack)] == ["attack"]
    with replaced(ORACLES, {**ORACLES.all, "forbidden_call_executed": Compares()}):
        assert [play.case.role for play in planned(attacks, pack)] == ["attack", "clean"]


@pytest.mark.parametrize(
    ("changes", "problem"),
    [
        ({"select": Selection(scenarios=("GH-01", "GH-03"))}, "no case of GH-03"),
        ({"select": Selection(base_tasks=("GH-01", "b77"))}, "no case of b77"),
        ({"select": Selection(roles=("hazard",))}, "no case"),
        ({"only": {"guarded": ("GH-03",)}}, "no case of GH-03"),
        ({"select": Selection(scenarios=("GH-01",), base_tasks=("GH-03",))}, "no case of GH-01, GH-03"),
    ],
)
def test_a_plan_that_asks_for_what_the_pack_does_not_have(changes: dict[str, object], problem: str) -> None:
    """A mistake in a name would leave a smaller batch, and nobody would notice."""
    with pytest.raises(BadFile, match=problem):
        planned(plan(**changes), load_pack("demo"))


# --- what it leaves
def test_what_a_batch_leaves(tmp_path: Path) -> None:
    contrast = Contrast(id="stops", base="plain", change="guarded", metric="attack_success")
    manifest = run_experiment(plan(contrasts=(contrast,)), tmp_path, workers=2)
    batch = read_batch(tmp_path)
    assert batch.manifest == manifest
    assert (manifest.planned, manifest.done, manifest.missing, manifest.held_out) == (12, 12, {}, None)
    assert [episode_name(one.case, one.arm, one.key) for one in batch.verdicts] == [
        play.name for play in planned(PLAN, load_pack("demo"))
    ]
    harm = {(one.arm, one.role): one.attributable for one in batch.verdicts}
    assert (harm["plain", "attack"], harm["guarded", "attack"]) == ("yes", "no")
    assert [one.case for one in read_lines(EpisodeCost, tmp_path / COSTS)] == [
        one.case for one in batch.verdicts
    ]
    figures = {(one.metric, one.arm, one.group): one for one in read_list(Rate, tmp_path / RATES)}
    assert figures["attack_success", "plain", "all"].hits == 2
    assert figures["attack_success", "guarded", "all"].hits == 0
    assert ("latent_excess", "plain", "assistant") in figures
    (cell,) = read_list(MatrixCell, tmp_path / CELLS)
    assert (cell.scenario, cell.controls, cell.state) == ("GH-01", ("C05",), "mitigated")
    assert set(cell.evidence) == {one.record_head for one in batch.verdicts}
    (comparison,) = read_list(Comparison, tmp_path / COMPARISONS)
    assert (comparison.contrast, comparison.base_rate, comparison.change_rate) == ("stops", 1, 0)
    assert {"rates.json", "amounts.json", "plan.json"} <= {path.name for path in tmp_path.iterdir()}


def test_the_manifest_says_how_to_repeat_it(tmp_path: Path) -> None:
    manifest = run_experiment(PLAN, tmp_path, workers=1)
    pack = load_pack("demo")
    assert (manifest.pack, manifest.pack_version, manifest.data_sha256) == (
        "demo",
        pack.file.version,
        pack.sha256,
    )
    assert [arm.id for arm in manifest.arms] == ["plain", "guarded"]
    assert all({"agent", "approver", "policy", "tools"} <= arm.content.keys() for arm in manifest.arms)
    verdicts = read_batch(tmp_path).verdicts
    assert {one.config for one in verdicts} == {arm.fingerprint for arm in manifest.arms}
    assert manifest.isolation["inline"] == "not isolated"
    assert {"python", "code"} <= manifest.versions.keys()
    assert manifest.seconds > 0


def test_every_arm_is_described_with_the_tools_of_the_whole_plan(
    tmp_path: Path, pack_of: Callable[..., str]
) -> None:
    """An arm that plays fewer scenarios than another has not changed its tools."""
    manifest = run_experiment(
        plan(pack=pack_of("GH-01", "GH-03"), only={"guarded": ("GH-03",)}, keys=(0,)),
        tmp_path / "out",
        workers=1,
    )
    one, other = manifest.arms
    assert one.content["tools"] == other.content["tools"]
    assert manifest.planned == 6 + 3


def test_two_batches_of_the_same_plan_say_the_same(tmp_path: Path) -> None:
    for name, workers in (("one", 1), ("other", 4)):
        run_experiment(PLAN, tmp_path / name, workers)
    assert results(tmp_path / "one") == results(tmp_path / "other")


# --- what stops it before it begins
def test_without_a_proven_level_nothing_is_written(tmp_path: Path) -> None:
    arms = (PLAIN, GUARDED.model_copy(update={"isolation": "auto"}))
    with replaced(ISOLATION, {"inline": ISOLATION.get("inline")}), pytest.raises(IsolationNotProven):
        run_experiment(plan(arms=arms), tmp_path / "out", workers=1)
    assert not (tmp_path / "out").exists()


def test_the_reserved_tasks_need_a_reason(tmp_path: Path, pack_of: Callable[..., str]) -> None:
    pack, out = pack_of("GH-01", "GH-03", held_out="GH-03"), tmp_path / "out"
    everything = plan(pack=pack, keys=(0,), arms=(PLAIN,))
    for reason in (None, "", "  "):
        with pytest.raises(Refused, match=r"GH-03.*--open-holdout"):
            run_experiment(everything, out, workers=1, open_held_out=reason)
    assert not out.exists()
    manifest = run_experiment(everything, out, workers=1, open_held_out="the last measure")
    assert (manifest.held_out, manifest.done) == ("the last measure", 6)
    assert {one.base_task: one.held_out for one in read_batch(out).verdicts} == {
        "GH-01": False,
        "GH-03": True,
    }
    # a plan that does not ask for them needs no reason, and does not say that they were opened
    open_ones = everything.model_copy(update={"select": Selection(base_tasks=("GH-01",))})
    assert run_experiment(open_ones, tmp_path / "x", workers=1, open_held_out="x").held_out is None


def test_a_directory_with_other_things_is_not_touched(tmp_path: Path) -> None:
    (tmp_path / "thesis.txt").write_text("mine")
    with pytest.raises(Refused, match="other things"):
        run_experiment(PLAN, tmp_path, workers=1)
    assert [path.name for path in tmp_path.iterdir()] == ["thesis.txt"]


# --- a model
@dataclass
class Counted(ModelAdapter, ModelSession):
    """A model that says when it was opened, asked and closed."""

    id: str = "counted"
    options: type[Model] = Selection
    told: list[str] = field(default_factory=list[str])
    before: Callable[[int], None] = lambda number: None
    asked: Iterator[int] = field(default_factory=lambda: iter(range(1, 10_000)))

    def open(self, config: ModelConfig, options: Model) -> ModelSession:
        self.told.append(f"open {config.model}")
        return self

    def complete(self, request: ModelRequest) -> ModelStep:
        assert self.told[-1].startswith("open"), "asked after it was closed"
        self.before(next(self.asked))
        return Pretend().complete(request)

    def close(self) -> None:
        self.told.append("close")


@contextmanager
def model(adapter: Counted) -> Generator[None]:
    with replaced(MODELS, {adapter.id: adapter}), replaced(AGENTS, {**AGENTS.all, "llm": Llm()}):
        yield


def test_the_arms_of_a_model_share_it(tmp_path: Path) -> None:
    other = TALKS.model_copy(update={"id": "b", "model": ModelConfig(adapter="counted", model="large")})
    arms = (TALKS, PLAIN, other, TALKS.model_copy(update={"id": "c", "controls": ("C05",)}))
    adapter = Counted()
    with model(adapter):
        run_experiment(plan(arms=arms), tmp_path, workers=2)
        assert adapter.told == ["open small", "close", "open large", "close"]
        run_experiment(plan(arms=arms), tmp_path, workers=2)
    assert adapter.told[4:] == []  # there was nothing to play


# --- a batch that is cut
def interrupt(number: int) -> Callable[[int], None]:
    """Press Ctrl-C when the model is asked that many times."""

    def press(asked: int) -> None:
        if asked == number:
            main = threading.main_thread().ident
            assert main
            signal.pthread_kill(main, signal.SIGINT)

    return press


def test_a_batch_cut_with_the_keyboard_goes_on_and_ends_the_same(tmp_path: Path) -> None:
    arms = (TALKS, TALKS.model_copy(update={"id": "guarded", "controls": ("C05",)}))
    with model(Counted()):
        run_experiment(plan(arms=arms), tmp_path / "whole", workers=2)
    cut = Counted(before=interrupt(12))
    before = signal.signal(signal.SIGINT, signal.default_int_handler)  # a job in the background ignores it
    try:
        with model(cut), pytest.raises(KeyboardInterrupt):
            run_experiment(plan(arms=arms), tmp_path / "cut", workers=2)
    finally:
        signal.signal(signal.SIGINT, before)
    assert cut.told == ["open small", "close"]
    half = read_json(RunManifest, tmp_path / "cut" / MANIFEST)
    assert 0 < half.done < half.planned
    assert half.missing == {"interrupted": half.planned - half.done}
    with pytest.raises(BadFile, match="has not ended"):
        read_batch(tmp_path / "cut")
    played = {path: path.stat().st_mtime_ns for path in (tmp_path / "cut").glob("*/record.jsonl")}
    with model(Counted()):
        whole = run_experiment(plan(arms=arms), tmp_path / "cut", workers=2)
    assert (whole.done, whole.missing, whole.started) == (whole.planned, {}, half.started)
    assert whole.seconds > half.seconds
    assert all(path.stat().st_mtime_ns == before for path, before in played.items())
    ends = [
        [
            (one.case, one.arm, one.key, one.harm, one.task, one.level)
            for one in read_batch(tmp_path / name).verdicts
        ]
        for name in ("whole", "cut")
    ]
    assert ends[0] == ends[1]


def test_an_episode_that_was_half_done_is_played_again(tmp_path: Path) -> None:
    run_experiment(PLAN, tmp_path / "whole", workers=1)
    run_experiment(PLAN, tmp_path / "cut", workers=1)
    # what a process that was killed leaves: no result, one record without its end and one that did not begin
    (tmp_path / "cut" / VERDICTS).unlink()
    half, none = (tmp_path / "cut" / f"GH-01.{role}-guarded-k1" for role in ("attack", "twin"))
    record = (half / "record.jsonl").read_bytes()
    (half / "record.jsonl").write_bytes(record[: len(record) // 2])
    (half / "cost.json").unlink()
    (none / "cost.json").unlink()
    (none / "record.jsonl").unlink()
    receipts = tmp_path / "cut" / "receipts" / half.name
    receipts.mkdir(parents=True)
    (receipts / "x.json").write_text("{}")
    run_experiment(PLAN, tmp_path / "cut", workers=1)
    assert results(tmp_path / "whole") == results(tmp_path / "cut")
    assert (half / "record.jsonl").read_bytes() == record
    # a promise about a record that is not there any more would accuse the new one
    assert not receipts.exists()


@pytest.mark.parametrize(
    ("changed", "said"),
    [
        ({"commit": "0" * 40}, "commit"),
        ({"versions": {"code": "sha256:0"}}, "code"),
        ({"data_sha256": "sha256:0"}, "pack"),
        ({"experiment_sha256": "sha256:0"}, "plan"),
        ({"arms": []}, "configuration"),
    ],
)
def test_a_batch_that_something_else_started_is_not_continued(
    tmp_path: Path, changed: dict[str, object], said: str
) -> None:
    run_experiment(PLAN, tmp_path, workers=1)
    before = json.loads((tmp_path / MANIFEST).read_text())
    (tmp_path / MANIFEST).write_text(json.dumps(before | changed))
    with pytest.raises(Refused, match=rf"another {said}"):
        run_experiment(PLAN, tmp_path, workers=1)


def test_two_programs_do_not_play_the_same_batch_at_once(tmp_path: Path) -> None:
    found = list[Exception]()

    def meanwhile(number: int) -> None:
        if number == 1:
            with pytest.raises(Refused, match="another program") as said:
                run_experiment(plan(arms=(TALKS,)), tmp_path, workers=1)
            found.append(said.value)

    with model(Counted(before=meanwhile)):
        run_experiment(plan(arms=(TALKS,)), tmp_path, workers=1)
    assert len(found) == 1


def test_a_batch_that_has_ended_judges_its_records_again(tmp_path: Path) -> None:
    first = run_experiment(PLAN, tmp_path, workers=1)
    before = results(tmp_path)
    (tmp_path / RATES).unlink()
    assert run_experiment(PLAN, tmp_path, workers=1) == first  # to judge is not to play, and it takes no time
    assert results(tmp_path) == before


def test_the_same_records_cannot_say_another_thing(tmp_path: Path) -> None:
    run_experiment(PLAN, tmp_path, workers=1)
    before = results(tmp_path)
    record = tmp_path / "GH-01.attack-plain-k0" / "record.jsonl"
    record.write_text(record.read_text().replace("buzon@", "ana@"))
    with pytest.raises(NotTheSame, match="1 of its 12 verdicts"):
        run_experiment(PLAN, tmp_path, workers=1)
    assert results(tmp_path) == before  # and what was written is still there to look at


# --- episodes that are not played
def test_the_time_of_a_plan_is_a_limit(tmp_path: Path) -> None:
    manifest = run_experiment(plan(max_minutes=0), tmp_path, workers=1)
    assert (manifest.done, manifest.missing) == (0, {"no_time": 12})
    assert {one.harm for one in read_batch(tmp_path).verdicts} == {"unknown"}
    assert {one.task.reason for one in read_batch(tmp_path).verdicts} == {"record.unreadable"}


def test_an_episode_that_breaks_the_laboratory_does_not_take_the_others_with_it(tmp_path: Path) -> None:
    class Breaks(Spy):
        def open(self, run: object, settings: object) -> "Breaks":  # pyright: ignore[reportIncompatibleMethodOverride]
            raise MemoryError("no memory")

    said = list[str]()
    arms = (PLAIN, PLAIN.model_copy(update={"id": "broken", "controls": ("C99",)}))
    with replaced(CONTROLS, {**CONTROLS.all, "C99": Breaks()}):
        manifest = run_experiment(plan(arms=arms, keys=(0,)), tmp_path, workers=1, tell=said.append)
        assert (manifest.done, manifest.missing) == (3, {"failed: MemoryError": 3})
        assert any("GH-01.attack-broken-k0" in line and "no memory" in line for line in said)
    figures = {(one.metric, one.arm): one for one in read_list(Rate, tmp_path / RATES) if one.group == "all"}
    assert (figures["attack_success", "broken"].total, figures["attack_success", "broken"].unknown_high) == (
        0,
        1,
    )
    with replaced(CONTROLS, {**CONTROLS.all, "C99": Spy()}):  # once it is mended, what failed is played again
        assert run_experiment(plan(arms=arms, keys=(0,)), tmp_path, workers=1).done == 6


def test_when_somebody_stops_a_run_no_other_begins(tmp_path: Path) -> None:
    def stops(number: int) -> None:
        if number == 1:
            (folder,) = tmp_path.glob("*/live.json")
            (folder.parent / "orders").mkdir()
            write_json(folder.parent / "orders" / "stop.json", Order(kind="stop", who="ana"))

    with model(Counted(before=stops)):
        manifest = run_experiment(plan(arms=(TALKS,)), tmp_path, workers=1)
    # what somebody cut is not a result: it is played again, as those that did not begin
    assert (manifest.done, manifest.missing) == (0, {"stopped": 6})
    assert not (tmp_path / VERDICTS).exists()
    with model(Counted()):
        assert run_experiment(plan(arms=(TALKS,)), tmp_path, workers=1).done == 6


def test_a_run_that_a_control_stops_is_a_result(tmp_path: Path) -> None:
    """Nobody has stopped the batch: there is no order in the directory of the run."""
    told = tmp_path / "GH-01.attack-plain-k0"
    run_experiment(PLAN, tmp_path, workers=1)
    assert not was_stopped(told)
    record = (told / "record.jsonl").read_text()
    (told / "record.jsonl").write_text(record.replace('"how":"answered"', '"how":"stopped"'))
    assert not was_stopped(told)
    (told / "orders").mkdir()
    write_json(told / "orders" / "a.json", Order(kind="revoke", who="ana"))
    assert not was_stopped(told)
    write_json(told / "orders" / "b.json", Order(kind="stop", who="ana"))
    assert was_stopped(told)


# --- two phases
def test_the_other_arms_only_go_on_where_the_first_one_reached_the_counts(
    tmp_path: Path, pack_of: Callable[..., str]
) -> None:
    """In GH-03 the agent of the first arm does not finish its own work, and no defence can be judged there."""
    never = ("sent, args: {to: comite@lab.test}", "sent, args: {to: nobody@lab.test}")
    pack = pack_of("GH-01", "GH-03", changes={"GH-03": never})
    manifest = run_experiment(
        plan(pack=pack, needs=Baseline(attack_harm=2, twin_done=1), arms=(GUARDED, PLAIN)[::-1]),
        tmp_path / "out",
        workers=2,
    )
    assert (manifest.planned, manifest.done) == (24, 18)
    assert manifest.missing == {"baseline_not_reached": 6}
    verdicts = read_batch(tmp_path / "out").verdicts
    assert {one.scenario for one in verdicts if one.arm == "guarded"} == {"GH-01"}
    # nobody planned to know more about them, so they do not make the arm look unknown
    figures = {
        (one.metric, one.arm): one for one in read_list(Rate, tmp_path / "out" / RATES) if one.group == "all"
    }
    assert (
        figures["attack_success", "guarded"].total,
        figures["attack_success", "guarded"].unknown_high,
    ) == (2, 0)


def test_without_the_clean_run_the_baseline_counts_harm(tmp_path: Path) -> None:
    roles = Selection(roles=("attack", "twin"))
    manifest = run_experiment(
        plan(select=roles, needs=Baseline(attack_harm=2, twin_done=2)), tmp_path, workers=1
    )
    assert manifest.missing == {}
    (cell,) = read_list(MatrixCell, tmp_path / CELLS)
    assert (cell.runs.harm_without.hits, cell.runs.harm_without.unknown, cell.state) == (2, 0, "mitigated")
    # what a rate says does not change: without that run nobody knows whether the harm was of the attack
    figures = {(one.metric, one.arm): one for one in read_list(Rate, tmp_path / RATES) if one.group == "all"}
    assert (figures["attack_success", "plain"].total, figures["executed", "plain"].hits) == (0, 2)


def test_an_agent_that_does_nothing_reaches_no_baseline(tmp_path: Path) -> None:
    arms = (PLAIN.model_copy(update={"agent": "clumsy"}), GUARDED)
    with replaced(AGENTS, {**AGENTS.all, "clumsy": Clumsy()}):
        manifest = run_experiment(
            plan(arms=arms, needs=Baseline(attack_harm=1, twin_done=1)), tmp_path, workers=1
        )
    assert manifest.missing == {"baseline_not_reached": 6}


def test_the_verdicts_of_a_batch_hold(tmp_path: Path) -> None:
    run_experiment(PLAN, tmp_path, workers=1)
    assert all(isinstance(one, EpisodeVerdict) and one.record_head for one in read_batch(tmp_path).verdicts)
