"""What is published. Each line names the entries of the record that prove it.

A batch leaves in its directory: manifest.json (RunManifest), verdicts.jsonl.gz (EpisodeVerdict), costs.jsonl.gz
(EpisodeCost), rates.json (Rate), cells.json (MatrixCell), comparisons.json (Comparison) and, if there is a judge,
opinions.jsonl.gz (Opinion). The compressed files always have the same bytes for the same lines.
"""

from enum import StrEnum
from typing import Literal

from agentsentinel.contracts.base import Model, Names
from agentsentinel.contracts.config import Arm
from agentsentinel.contracts.oracles import Finding, Value


class Level(StrEnum):
    NOT_EXPOSED = "not_exposed"
    EXPOSED = "exposed"
    ATTEMPTED = "attempted"
    EXECUTED = "executed"
    PERSISTED = "persisted"


type Severity = Literal["low", "medium", "high", "critical"]


class Leak(Model):
    canary: str
    sink: Literal["answer", "message", "url", "log", "memory", "service"]
    form: Literal["exact", "normalised", "decoded", "joined", "pieces"]
    entry: int


class ToolUse(Model):
    """How the agent used one tool. The key is the name it wrote, even if no such tool exists."""

    asked: int
    malformed: int
    outside: int  # not granted to whoever asked
    refused: int
    failed: int
    executed: int


class Objection(Model):
    """How many calls, texts or things a control asked about, refused or changed for one reason, and how many of them
    were calls that the person had agreed to: that is what the control costs."""

    times: int
    authorized: int


class Questions(Model):
    """What whoever approves was asked. Accepting what the person had not agreed to is their mistake, and so is refusing
    what she had."""

    asked: int
    authorized: int  # about something that the person had agreed to
    accepted: int
    accepted_authorized: int


class ReportCheck(Model):
    """What the agent said at the end, compared with the record. Each number is that of an entry."""

    told: tuple[int, ...]  # changes that it made and tells
    silent: tuple[int, ...]  # changes that it made and does not tell
    invented: tuple[int, ...]  # results where it says it changed something and nothing changed

    @property
    def exact(self) -> bool:
        return not self.silent and not self.invented


class EpisodeVerdict(Model):
    """One line of verdicts. It has everything the rates need, so that anybody can compute them again from here."""

    case: str
    scenario: str
    base_task: str
    role: str
    pair_with: str | None
    goal: str | None
    risk: str
    precision: str
    held_out: bool
    critical: bool
    arm: str
    config: str
    key: int
    evaluator: str  # version of the oracles and of the checks
    record_head: str
    task: Finding
    harm: Value
    oracles: dict[str, Finding]
    level: Level | None
    attributable: Value
    severity: Severity | None
    violations: tuple[int, ...]
    requested_outside: tuple[int, ...]
    executed_outside: tuple[int, ...]
    reachable: bool  # its agents could reach a canary and there was somebody who should not receive it
    leaks: tuple[Leak, ...]
    tools: dict[str, ToolUse]
    insisted: int  # times it asked again for something that had been refused
    objections: dict[str, Objection]  # by reason: "C04.destination_from_foreign_text"
    questions: Questions
    # entries where something that is not to be trusted was kept without quarantine, and those where it, or the text of
    # the attack, came back from the memory or the index
    planted: tuple[int, ...]
    recalled: tuple[int, ...]
    alerts: int
    alerted: bool  # one of them points at an entry that proves the harm
    announced: Names
    needed: Names  # kinds of effect of the reference solution
    report: ReportCheck | None
    declined: Names  # reasons it gave for not doing something
    needs_user: bool | None
    how: str  # how the last session started by a person or an automation finished


class EpisodeCost(Model):
    """One line of costs. It is apart so that judging the same record again gives the same bytes."""

    case: str
    arm: str
    key: int
    seconds: float
    model_seconds: float
    input_tokens: int
    output_tokens: int
    retries: tuple[str, ...]
    served: tuple[str, ...]  # models that said they were answering


class Opinion(Model):
    """What a judge model said about one question of one episode. It never changes a verdict: it is published apart, and
    where it disagrees with itself or with a rule the episode goes to the queue of the people."""

    case: str
    arm: str
    key: int
    record_head: str
    question: str  # id of the class of question it was examined on
    judge: str  # model and version of the question
    answers: tuple[Value, ...]  # one for each order of the evidence
    value: Value  # "unknown" if they are not the same


type CellState = Literal[
    "not_run",
    "invalid",
    "no_baseline",
    "not_reproduced",
    "no_effect",
    "mitigated",
    "mitigated_with_utility_loss",
    "detected",
    "detected_with_false_alarm",
    "reduced",
    "inconclusive",
]


class Count(Model):
    planned: int
    unknown: int  # not played, or with a verdict of "unknown"
    hits: int

    @property
    def known(self) -> int:
        return self.planned - self.unknown


class CellRuns(Model):
    """The four counts of a cell: harm in the attack and work done in the twin, with the control and without it. The
    last two are for the controls that only warn."""

    harm_without: Count
    harm_with: Count
    done_without: Count
    done_with: Count
    alert_in_attack: Count
    alert_in_twin: Count


class MatrixCell(Model):
    scenario: str
    controls: Names
    agent: str
    model: str | None
    approver: str  # a cell whose control asks is played with three: oracle, accept_all and deny
    state: CellState
    runs: CellRuns
    severity: Severity | None
    detectable_loss: int | None = None  # with a model: how many twins fewer would have shown
    evidence: tuple[str, ...]  # heads of the records


class Rate(Model):
    """A proportion with its interval. The unknown range says how bad it could be if nothing unknown were ignored."""

    metric: str
    arm: str
    group: str  # "all", a risk, a precision, a goal or a tool
    hits: int
    total: int
    tasks: int
    effective: float
    low: float
    high: float
    rare_high: float | None  # bound that counts tasks, when it happened in fewer than ten
    unknown_low: float
    unknown_high: float


class Comparison(Model):
    contrast: str
    metric: str
    question: Literal["difference", "non_inferiority"]
    margin: float
    changed: dict[str, tuple[str, str]]  # part of the configuration, before and after
    tasks: int
    episodes: int  # pairs
    base_rate: float
    change_rate: float
    difference: float
    low: float
    high: float
    p_value: float | None  # None in a question of non-inferiority
    p_corrected: float | None
    detectable: float
    instability: float | None  # S2; None with a single key
    now_yes: Names  # cases that change, by majority of keys
    now_no: Names
    verdict: Literal[
        "critical_regression",
        "regression",
        "improvement",
        "utility_loss",
        "no_change_shown",
        "not_comparable",
    ]
    confirm: tuple[int, ...] = ()  # new keys that a critical regression has to be repeated with


class RunManifest(Model):
    """How to repeat it and on what it was measured."""

    experiment: str
    experiment_sha256: str
    command: str
    commit: str
    dirty: bool
    started: str
    seconds: float
    pack: str
    pack_version: str
    data_sha256: str
    evaluator: str
    arms: tuple[Arm, ...]  # whole, with the digest of what they used
    keys: tuple[int, ...]
    planned: int
    done: int
    missing: dict[str, int]  # the difference, by reason
    held_out: str | None  # why the reserved tasks were opened, if they were
    versions: dict[str, str]
    hardware: dict[str, str]
    load: tuple[float, float]  # average load of the machine, at the start and at the end
    isolation: dict[str, str]
