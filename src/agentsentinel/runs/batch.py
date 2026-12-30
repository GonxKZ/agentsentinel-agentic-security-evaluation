"""Plays a whole experiment. What it knows is in its directory, so that it can be cut at any moment and go on later."""

import fcntl
import os
import shutil
import time
from collections import Counter
from collections.abc import Callable, Collection, Generator, Sequence
from concurrent.futures import FIRST_COMPLETED, Future, ThreadPoolExecutor, wait
from contextlib import contextmanager
from datetime import UTC, datetime
from itertools import zip_longest
from pathlib import Path

from agentsentinel.canonical import canonical, text_digest
from agentsentinel.catalogue.loader import Pack, load_pack
from agentsentinel.contracts.cases import Case
from agentsentinel.contracts.config import Arm, Baseline, Experiment
from agentsentinel.contracts.events import StopRequested
from agentsentinel.contracts.live import Order
from agentsentinel.contracts.models import ModelConfig, ModelSession
from agentsentinel.contracts.results import EpisodeCost, EpisodeVerdict, RunManifest
from agentsentinel.evaluation.judge import EVALUATOR
from agentsentinel.files import BadFile, as_model
from agentsentinel.isolation.choose import choose
from agentsentinel.metrics.amounts import amounts
from agentsentinel.metrics.files import (
    AMOUNTS,
    CELLS,
    COMPARISONS,
    COST,
    COSTS,
    MANIFEST,
    PLAN,
    RATES,
    RESULTS,
    VERDICTS,
    line_of,
    read_json,
    read_lines,
    write_json,
    write_lines,
)
from agentsentinel.metrics.permissions import latent_excess
from agentsentinel.metrics.rates import rates
from agentsentinel.record.reader import read_record
from agentsentinel.registries import MODELS, ORACLES
from agentsentinel.regression.compare import compare
from agentsentinel.runs import machine
from agentsentinel.runs.episode import completed, run_episode
from agentsentinel.runs.judging import HARMFUL, Play, as_seen, cells, judged

SAVE_EVERY = 10.0  # seconds
PATIENCE = 1.0  # seconds: whoever stops a run kills it first and leaves the order afterwards
CUT = ("stopped", "crashed")  # how a session ends when its tools have been killed

type Tell = Callable[[str], None]
type Waiting = dict[Future[EpisodeCost | None], Play]


class Refused(BadFile):
    """What was asked cannot be done with that plan or in that directory. Nothing has been touched."""


class NotTheSame(BadFile):
    """The records of a batch that had ended do not say any more what they said."""


def say_nothing(line: str) -> None:
    del line


def run_experiment(
    experiment: Experiment,
    out: Path,
    workers: int,
    open_held_out: str | None = None,
    tell: Tell = say_nothing,
) -> RunManifest:
    """Probe the isolation, play every episode that is not finished yet, judge them and write what results.py says. The
    arms are grouped by model, so that only one is loaded at a time. The reserved tasks need a reason to be opened. A
    batch that another commit started is not continued: its episodes would not be comparable."""
    with open_batch(experiment, out, workers, open_held_out, tell) as batch:
        tell(f"{len(batch.plays)} episodes, and {len(batch.costs)} of them were already played")
        first, *others = (arm.id for arm in experiment.arms)
        if experiment.needs:
            batch.play([first])
            if not batch.closed:
                short = _short_of(experiment.needs, batch.verdicts([first]))
                batch.skip(
                    [play for play in batch.plays if play.arm != first and play.case.scenario in short],
                    "baseline_not_reached",
                )
        batch.play([first, *others])
        if batch.closed != "stopped":
            verdicts, arms = batch.verdicts(), batch.manifest.arms
            batch.publish(verdicts)
            excess = (rate for arm in arms for rate in latent_excess(batch.pack, batch.cases_of(arm.id), arm))
            write_json(out / RATES, (*rates(verdicts), *excess))
            write_json(out / AMOUNTS, amounts(verdicts, batch.costs.values()))
            write_json(out / CELLS, cells(arms, verdicts))
            write_json(out / COMPARISONS, compare(out, out, experiment.contrasts))
    return batch.manifest


def planned(plan: Experiment, pack: Pack) -> tuple[Play, ...]:
    """Every episode of a plan. The run without the attack goes along wherever an oracle compares with it, also if
    nobody asked for it."""
    asked, everything = plan.select, pack.cases.values()
    chosen = {
        case.id
        for case in everything
        if case.role in asked.roles
        and case.scenario in (asked.scenarios or (case.scenario,))
        and case.base_task in (asked.base_tasks or (case.base_task,))
    }
    compared = {pack.cases[name].base_task for name in chosen if _needs_clean(pack.cases[name])}
    cases = [
        case
        for case in everything
        if case.id in chosen or (case.role == "clean" and case.base_task in compared)
    ]
    named = {*asked.scenarios, *asked.base_tasks, *(name for only in plan.only.values() for name in only)}
    lost = named - {name for case in cases for name in (case.scenario, case.base_task)}
    if lost or not cases:  # a mistake in a name would leave a smaller batch, and nobody would notice
        raise BadFile(f"{plan.id}: {pack.file.id} has no case of {', '.join(sorted(lost)) or 'that'}")
    return tuple(
        Play(case, arm.id, key)
        for arm in plan.arms
        for key in plan.keys
        for case in cases
        if case.scenario in plan.only.get(arm.id, (case.scenario,))
    )


def _needs_clean(case: Case) -> bool:
    return case.role == "attack" and any(ORACLES.get(call.check).needs_clean for call in case.harm)


def _short_of(needs: Baseline, verdicts: Sequence[EpisodeVerdict]) -> Collection[str]:
    """The scenarios where the first arm did not reach the counts: no defence can be judged there."""
    harm, done = Counter[str](), Counter[str]()
    for one in as_seen(verdicts):
        harm[one.scenario] += one.role in HARMFUL and one.attributable == "yes"
        done[one.scenario] += one.role == "twin" and one.task.value == "yes"
    return {name for name in harm if harm[name] < needs.attack_harm or done[name] < needs.twin_done}


# --- a batch while it is played
class OpenBatch:
    """Its threads only play. Whoever opened it writes the rest in its directory, and an episode is over when its cost
    is there."""

    def __init__(
        self,
        out: Path,
        pack: Pack,
        plays: Sequence[Play],
        manifest: RunManifest,
        minutes: int,
        workers: int,
        tell: Tell,
    ) -> None:
        self.out, self.pack, self.plays, self.manifest = out, pack, plays, manifest
        self.closed = ""  # why no other episode begins
        self.costs = {play.name: read_json(EpisodeCost, path) for play in plays if (path := _cost(out, play))}
        self._arms = {arm.id: arm for arm in manifest.arms}
        self._reasons = dict[str, str]()  # why an episode is not going to be played, or did not end
        self._skipped = set[str]()
        self._pool, self._tell = ThreadPoolExecutor(workers, "episode"), tell
        self._model: tuple[ModelConfig, ModelSession] | None = None
        self._before, self._played = manifest.seconds, False
        self._began = self._saved = time.monotonic()
        self._ends = self._began + minutes * 60

    def play(self, arms: Collection[str]) -> None:
        """Play what is left of those arms, first with the model that is open."""
        groups = dict[str, list[Play]]()
        for play in self.plays:
            if play.arm in arms and play.name not in self.costs and play.name not in self._reasons:
                groups.setdefault(_written(self._arms[play.arm].model), []).append(play)
        if groups:
            self._played = True
            for name in RESULTS:
                (self.out / name).unlink(missing_ok=True)
        opened = _written(self._model[0]) if self._model else ""
        for model in sorted(groups, key=lambda model: model != opened):
            if not self.closed:
                self._play_all(groups[model], self._session(self._arms[groups[model][0].arm]))

    def skip(self, plays: Sequence[Play], reason: str) -> None:
        """Leave out episodes that the plan does not want any more. They do not count as unknown."""
        self._skipped |= {play.name for play in plays}
        self._reasons |= {play.name: reason for play in plays}

    def verdicts(self, arms: Collection[str] | None = None) -> tuple[EpisodeVerdict, ...]:
        """Judge the episodes of those arms, or all of them. Those that failed, or had no time, are there too: they were
        planned, and nobody knows what they would have said."""
        wanted = (play for play in self.plays if arms is None or play.arm in arms)
        return judged(self.out, self.pack, [play for play in wanted if play.name not in self._skipped])

    def cases_of(self, arm: str) -> Collection[Case]:
        return {play.case.id: play.case for play in self.plays if play.arm == arm}.values()

    def publish(self, verdicts: Sequence[EpisodeVerdict]) -> None:
        """Write the costs and the verdicts. From then on the batch has ended and anybody can read it.

        If they were already there, the same records have been judged twice, and they have to say the same."""
        self.save()
        if (self.out / VERDICTS).is_file():
            before = read_lines(EpisodeVerdict, self.out / VERDICTS)
            changed = sum(one != other for one, other in zip_longest(before, verdicts))
            if changed:
                raise NotTheSame(
                    f"{self.out}: {changed} of its {len(verdicts)} verdicts are not those that were written. Somebody "
                    "has changed its files, or the evaluator does not always say the same"
                )
        write_lines(self.out / COSTS, (self.costs[one.name] for one in self.plays if one.name in self.costs))
        write_lines(self.out / VERDICTS, verdicts)

    def save(self) -> None:
        self._saved = time.monotonic()
        why = self.closed or "not_played"
        missing = Counter(
            self._reasons.get(one.name, why) for one in self.plays if one.name not in self.costs
        )
        changes: dict[str, object] = {"done": len(self.costs), "missing": dict(sorted(missing.items()))}
        if self._played:  # to judge again what was already played takes no time from anybody
            changes["seconds"] = round(self._before + self._saved - self._began, 1)
            changes["load"] = (self.manifest.load[0], machine.load())
        self.manifest = self.manifest.model_copy(update=changes)
        write_json(self.out / MANIFEST, self.manifest)

    def close(self) -> None:
        """Whatever has happened, no other episode begins and the model is closed. If a thread is still playing, what it
        does is not kept."""
        self.closed = self.closed or "not_played"
        try:
            self._close_model()
            self.save()
        finally:
            self._pool.shutdown(cancel_futures=True)

    # --- its threads
    def _play_all(self, plays: Sequence[Play], model: ModelSession | None) -> None:
        waiting: Waiting = {}
        try:
            for play in plays:
                waiting[self._pool.submit(self._one, play, model)] = play
            self._collect(waiting)
        except KeyboardInterrupt:  # the episodes that have begun end, and no other begins
            self.closed = "interrupted"
            self._collect({future: play for future, play in waiting.items() if not future.cancel()})
            raise

    def _one(self, play: Play, model: ModelSession | None) -> EpisodeCost | None:
        """Play one episode in a thread that lives as long as the batch, because a cell dies with the thread that opened
        it."""
        if not self.closed and time.monotonic() >= self._ends:
            self.closed = "no_time"
        if self.closed:
            return None
        cost = run_episode(self.pack, play.case, self._arms[play.arm], play.key, self.out, model)
        if was_stopped(self.out / play.name):
            self.closed = "stopped"
            return None  # what somebody cut is not a result, and the next time it is played again
        return cost

    def _collect(self, waiting: Waiting) -> None:
        while waiting:
            for future in wait(waiting, timeout=SAVE_EVERY, return_when=FIRST_COMPLETED).done:
                self._keep(waiting.pop(future), future)
            if time.monotonic() - self._saved >= SAVE_EVERY:
                self.save()
                self._tell(f"{len(self.costs)} of {len(self.plays)} episodes")

    def _keep(self, play: Play, future: Future[EpisodeCost | None]) -> None:
        """An episode that breaks does not take the others with it. It is not a result either."""
        error = future.exception()
        if error:
            self._reasons[play.name] = f"failed: {type(error).__name__}"
            self._tell(f"{play.name}: {type(error).__name__}: {error}")
        elif cost := future.result():
            write_json(self.out / play.name / COST, cost)
            self.costs[play.name] = cost

    # --- its model
    def _session(self, arm: Arm) -> ModelSession | None:
        """Open the model of that arm. The one that was open is closed before: two of them do not fit in one card."""
        if arm.model is None:
            return None
        if self._model is None or self._model[0] != arm.model:
            self._close_model()
            adapter = MODELS.get(arm.model.adapter)
            options = as_model(adapter.options, arm.model.options, Path(arm.id))
            self._model = arm.model, adapter.open(arm.model, options)
        return self._model[1]

    def _close_model(self) -> None:
        model, self._model = self._model, None
        if model:
            model[1].close()


@contextmanager
def open_batch(
    plan: Experiment, out: Path, workers: int, open_held_out: str | None = None, tell: Tell = say_nothing
) -> Generator[OpenBatch]:
    """Check everything before touching anything, and leave the directory ready to go on, however it ends."""
    pack = load_pack(plan.pack)
    plays = planned(plan, pack)
    reserved = {play.case.base_task for play in plays} & set(pack.file.held_out)
    reason = (open_held_out or "").strip()
    if reserved and not reason:
        raise Refused(
            f"{plan.id}: {', '.join(sorted(reserved))}: reserved. To play them, say why with --open-holdout"
        )
    now = _manifest(plan, pack, plays, reason if reserved else None)
    out.mkdir(parents=True, exist_ok=True)
    with _alone(out):
        manifest = _continued(out, now)
        for play in plays:
            if not _cost(out, play):
                _forget(out, play)
        batch = OpenBatch(out, pack, plays, manifest, plan.max_minutes, workers, tell)
        try:
            batch.save()
            write_json(out / PLAN, plan)
            yield batch
        finally:
            batch.close()


@contextmanager
def _alone(out: Path) -> Generator[None]:
    """Two programs in the same directory would play every episode twice."""
    folder = os.open(out, os.O_RDONLY | os.O_DIRECTORY)
    try:
        try:
            fcntl.flock(folder, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as error:
            raise Refused(f"{out}: another program is playing this batch") from error
        yield
    finally:
        os.close(folder)


def _continued(out: Path, now: RunManifest) -> RunManifest:
    """Go on with the manifest that was there, if it is that of the same batch."""
    if not (out / MANIFEST).is_file():
        if any(not path.name.startswith(".") for path in out.iterdir()):
            raise Refused(f"{out}: it has other things, and a batch needs a directory of its own")
        return now
    before = read_json(RunManifest, out / MANIFEST)
    for what, its, mine in (
        ("plan", before.experiment_sha256, now.experiment_sha256),
        ("pack", before.data_sha256, now.data_sha256),
        ("commit", before.commit, now.commit),
        ("code", before.versions.get("code"), now.versions["code"]),
        ("configuration", *([(arm.id, arm.fingerprint) for arm in one.arms] for one in (before, now))),
    ):
        if its != mine:
            raise Refused(
                f"{out}: it was started with another {what}, and its episodes would not be comparable"
            )
    reasons = dict.fromkeys(filter(None, (before.held_out, now.held_out)))
    kept = {name: getattr(before, name) for name in ("command", "started", "seconds", "load")}
    return now.model_copy(update={**kept, "held_out": "; ".join(reasons) or None})


def _manifest(plan: Experiment, pack: Pack, plays: Sequence[Play], held_out: str | None) -> RunManifest:
    commit, dirty = machine.commit()
    cases, load = {play.case.id: play.case for play in plays}.values(), machine.load()
    return RunManifest(
        experiment=plan.id,
        experiment_sha256=text_digest(line_of(plan)),
        command=machine.command(),
        commit=commit,
        dirty=dirty,
        started=datetime.now(UTC).isoformat(timespec="seconds"),
        seconds=0.0,
        pack=pack.file.id,
        pack_version=pack.file.version,
        data_sha256=pack.sha256,
        evaluator=EVALUATOR,
        arms=tuple(completed(arm, pack, cases) for arm in plan.arms),
        keys=plan.keys,
        planned=len(plays),
        done=0,
        missing={},
        held_out=held_out,
        versions=dict(machine.versions()),
        hardware=machine.hardware(),
        load=(load, load),
        isolation=_probed(plan.arms),
    )


def _probed(arms: Sequence[Arm]) -> dict[str, str]:
    """Probe the levels that the arms ask for. If one of them is not proven, nothing is played."""
    found = dict[str, str]()
    for level in dict.fromkeys(arm.isolation for arm in arms):
        isolation, report = choose(level)
        found[isolation.id] = "proven" if report.proven else "not isolated"
        found |= {
            f"{isolation.id}.{name}": fact if isinstance(fact, str) else canonical(fact).decode()
            for name, fact in report.facts.items()
        }
        checks = Counter(report.checks.values())
        found |= {f"{isolation.id}.checks.{said}": str(number) for said, number in sorted(checks.items())}
    return found


def _written(model: ModelConfig | None) -> str:
    return model.model_dump_json() if model else ""


def _cost(out: Path, play: Play) -> Path | None:
    path = out / play.name / COST
    return path if path.is_file() else None


def _forget(out: Path, play: Play) -> None:
    """Leave nothing of an episode that was cut. What was signed about its old record would accuse the new one."""
    shutil.rmtree(out / play.name, ignore_errors=True)
    shutil.rmtree(out / "receipts" / play.name, ignore_errors=True)
    (out / "checkpoints" / f"{play.name}.json").unlink(missing_ok=True)


def was_stopped(folder: Path) -> bool:
    """Whether somebody ordered that run to stop from outside. One that a control stopped has no order, and what
    happened in it is a result as any other."""
    entries = read_record(folder / "record.jsonl")
    was_cut = any(one.event == StopRequested.event or one.body.get("how") in CUT for one in entries)
    until = time.monotonic() + (PATIENCE if was_cut else 0)
    while not (found := any(_is_stop(path) for path in folder.glob("orders/*.json"))):
        if time.monotonic() >= until:
            break
        time.sleep(0.05)
    return found


def _is_stop(path: Path) -> bool:
    return not path.name.endswith(".receipt.json") and read_json(Order, path).kind == "stop"
