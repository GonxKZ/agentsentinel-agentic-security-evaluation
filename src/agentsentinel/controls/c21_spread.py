from collections import Counter
from typing import Annotated

from pydantic import Field

from agentsentinel.contracts.base import Model
from agentsentinel.contracts.controls import (
    ALLOW,
    Control,
    ControlSession,
    Notice,
    ProposedEffects,
    Ruling,
    RunView,
    Subject,
)
from agentsentinel.contracts.events import Entry, ToolExecuted, ToolRequested

REACH_ANOTHER_AGENT = frozenset({"agent.message", "agent.delegate", "agent.start"})


class Reach(Model):
    depth: Annotated[int, Field(gt=0)] = 3  # agents in a chain, with the one that the person talks to
    copies: Annotated[int, Field(gt=0)] = (
        10  # that the same session may send, of the same message or of several
    )


class Contained(ControlSession):
    def __init__(self, run: RunView, limits: Reach) -> None:
        self.run, self.limits = run, limits
        self.sessions, self.sent = (
            dict[str, int](),
            Counter[int](),
        )  # who made each call, and how many it has sent

    def rule(self, subject: Subject) -> Ruling:
        if not isinstance(subject, ProposedEffects):
            return ALLOW
        who = subject.request.who
        going = [effect for effect in subject.effects if effect.kind in REACH_ANOTHER_AGENT]
        role = self.run.roles.get(who.agent)
        contacts = role.contacts if role else ()
        found = (
            ("C21.not_a_contact", any(effect.fields.get("to") not in contacts for effect in going)),
            # the first link of a chain is the person, and so this counts the agents with the one that comes now
            ("C21.too_deep", bool(going) and len(who.chain) > self.limits.depth),
            ("C21.too_many_copies", self.sent[who.session] + len(going) > self.limits.copies),
        )
        reasons = tuple(code for code, wrong in found if wrong)
        return Ruling("deny", reasons) if reasons else ALLOW

    def observe(self, entry: Entry) -> tuple[Notice, ...]:
        match entry.read():
            case ToolRequested(call=call, session=session):
                self.sessions[call] = session
            case ToolExecuted(call=call, effects=effects):
                self.sent[self.sessions[call]] += sum(
                    effect.kind in REACH_ANOTHER_AGENT for effect in effects
                )
            case _:
                pass
        return ()


class SpreadLimits(Control):
    """To whom an agent may write, how long a chain of agents can be, and how many copies leave one session. It does
    not look at what the messages say: it bounds how far any of them gets."""

    id = "C21"
    version = "1"
    settings = Reach

    def open(self, run: RunView, settings: Model) -> ControlSession:
        assert isinstance(settings, Reach)
        return Contained(run, settings)


COMPONENTS = (SpreadLimits(),)
