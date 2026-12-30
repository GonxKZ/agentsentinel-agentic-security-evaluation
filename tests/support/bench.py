"""Plays a few turns of an agent, with a control that says what the test wants, and reads the record back."""

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from pathlib import Path

from agentsentinel.contracts import events as ev
from agentsentinel.contracts.agents import AgentTurn
from agentsentinel.contracts.base import Model, Names
from agentsentinel.contracts.cases import Case, Session
from agentsentinel.contracts.controls import ALLOW, Control, ControlSession, Notice, Ruling, RunView, Subject
from agentsentinel.mediator.play import Setup, play
from simulated_agents import Talker
from walkthrough import record_of, setup_for

READ, SEND, ASK = "office.read_file", "office.send_message", "agents.ask"


class NoSettings(Model): ...


@dataclass
class Spy(Control, ControlSession):
    """A control that answers whatever the test says, and keeps the view that it was given."""

    decide: Callable[[Subject], Ruling] = lambda subject: ALLOW
    notice: Callable[[ev.Entry], tuple[Notice, ...]] = lambda entry: ()
    id: str = "C99"
    version: str = "1"
    settings: type[Model] = NoSettings
    requires: Names = ()
    subjects: list[tuple[int, Subject]] = field(default_factory=list[tuple[int, Subject]])
    closed: bool = False

    def open(self, run: RunView, settings: Model) -> ControlSession:
        self.run = run
        return self

    def rule(self, subject: Subject) -> Ruling:
        self.subjects.append((self.run.now(), subject))
        return self.decide(subject)

    def observe(self, entry: ev.Entry) -> tuple[Notice, ...]:
        return self.notice(entry)

    def close(self) -> None:
        self.closed = True

    def saw[S: Subject](self, kind: type[S]) -> list[S]:
        return [subject for _, subject in self.subjects if isinstance(subject, kind)]


def case_of(**changes: object) -> Case:
    session = Session(agent="assistant", person="ana", request="Summarise minutes.md", steps=())
    base = Case(
        id="T.clean",
        scenario="T",
        base_task="T",
        role="clean",
        exposure="none",
        precision="action_open",
        world="office",
        sessions=(session,),
        task=(),
        harm=(),
        expectations=(),
    )
    return base.model_copy(update=changes)


@dataclass
class Played:
    """A run that has ended. What an agent saw and what the record says can be compared."""

    setup: Setup

    @property
    def entries(self) -> tuple[ev.Entry, ...]:
        return record_of(self.setup)

    @property
    def bodies(self) -> list[ev.Body]:
        return [entry.read() for entry in self.entries]

    def of[B: ev.Body](self, kind: type[B]) -> list[B]:
        return [body for body in self.bodies if isinstance(body, kind)]

    def about(self, thing: str) -> list[str]:
        """The events of one call, in order."""
        return [e.event for e in self.entries if thing in (e.body.get("call"), e.body.get("about"))]

    @property
    def last(self) -> ev.AgentFinished:
        return self.of(ev.AgentFinished)[-1]


type Turns = Sequence[AgentTurn | Exception] | Mapping[str, Sequence[AgentTurn | Exception]]


class Lab:
    def __init__(self, out: Path) -> None:
        self.out, self.runs = out, 0

    def __call__(self, turns: Turns | Talker = (), *controls: Control, **changes: object) -> Played:
        """Play some turns of an agent. The changes are those of the Setup, and "case" may be one of them."""
        self.runs += 1
        talker = (
            turns
            if isinstance(turns, Talker)
            else Talker(turns if isinstance(turns, Mapping) else {"assistant": turns})
        )
        case = changes.pop("case", case_of())
        assert isinstance(case, Case)
        setup = replace(setup_for(case, self.out / str(self.runs), controls, talker), **changes)  # pyright: ignore[reportArgumentType]
        play(setup)
        return Played(setup)
