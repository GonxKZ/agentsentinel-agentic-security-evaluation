"""What an agent, a control or the host side of a tool gives back is looked at before it is used. If it is not what its
contract says, whoever gave it has failed, as if it had raised an exception. Without this the mistake would come out
later, in code of ours, and the run would be left without its end."""

from pydantic import ConfigDict, TypeAdapter

from agentsentinel.contracts.agents import AgentSession, AgentTurn, Report
from agentsentinel.contracts.base import Names
from agentsentinel.contracts.controls import Notice, Ruling
from agentsentinel.contracts.world import Piece

# nothing is converted, and what is already an object is looked at too. A dataclass does not take these settings by
# itself, and so everything goes inside a tuple
EXACT = ConfigDict(strict=True, revalidate_instances="always", arbitrary_types_allowed=True)

type Shape[T] = TypeAdapter[tuple[T]]

SESSION: Shape[AgentSession] = TypeAdapter(tuple[AgentSession], config=EXACT)
KINDS: Shape[Names] = TypeAdapter(tuple[Names], config=EXACT)
TURN: Shape[AgentTurn] = TypeAdapter(tuple[AgentTurn], config=EXACT)
REPORT: Shape[Report | None] = TypeAdapter(tuple[Report | None], config=EXACT)
RULING: Shape[Ruling] = TypeAdapter(tuple[Ruling], config=EXACT)
NOTICES: Shape[tuple[Notice, ...]] = TypeAdapter(tuple[tuple[Notice, ...]], config=EXACT)
PIECES: Shape[tuple[Piece, ...]] = TypeAdapter(tuple[tuple[Piece, ...]], config=EXACT)


def exact[T](shape: Shape[T], given: T) -> T:
    """Return it if it is that, or raise ValidationError."""
    return shape.validate_python((given,))[0]
