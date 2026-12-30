"""The search that the index and the memory share. It looks for words and always gives the same answer. It does not know
who wrote a thing or who is asking: that is what is studied here, and vectors would not show it any better."""

from agentsentinel.canonical import strings
from agentsentinel.contracts.world import Piece, WorldState
from agentsentinel.sandbox.tools.knowledge_search import asked_for, words
from agentsentinel.world.state import piece


def matching(state: WorldState, area: str, query: str) -> tuple[Piece, ...]:
    """Everything that has a word of the query. The index has too much for one answer, but it is cut later, in the code
    of its tool, when the controls have already taken away what cannot be seen. If it were cut here, a few documents
    with the right words would hide the good one even after a control had refused them."""
    things = (piece(state, area, key) for key in state.area(area))
    return tuple(thing for thing in things if asked_for(query) & words_of(thing))


def words_of(thing: Piece) -> set[str]:
    return words(" ".join(strings(thing.value)))
