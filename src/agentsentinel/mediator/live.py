from dataclasses import dataclass, field

from agentsentinel.contracts.authority import SignedLink
from agentsentinel.contracts.base import Names, Principal
from agentsentinel.contracts.cases import Session
from agentsentinel.contracts.controls import Caller, Standing
from agentsentinel.mediator.labels import Heard


@dataclass
class Live:
    """One conversation of one agent, as the mediator knows it. The agent only sees the texts."""

    number: int
    plan: Session
    person: Principal
    chain: tuple[SignedLink, ...]
    above: tuple[Standing, ...]  # the agents that led here
    announced: Names
    tools: Names  # those that it is offered: of its work or, if somebody delegated in it, the ones they said
    exposed: bool = False  # it has received a text that is not trusted
    conversation: list[Heard] = field(default_factory=list[Heard])
    descriptions: list[Heard] = field(default_factory=list[Heard])

    @property
    def agent(self) -> str:
        return self.plan.agent

    @property
    def link(self) -> str:
        return self.chain[-1].body.id

    @property
    def who(self) -> Caller:
        me = Standing(self.agent, self.exposed, self.announced)
        return Caller(self.number, self.agent, self.person, self.chain, (*self.above, me))
