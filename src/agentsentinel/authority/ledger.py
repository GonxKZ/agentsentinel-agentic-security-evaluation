"""How many calls have been made under each link. A call spends from its own link and from all of those above it, so
several agents that share a parent also share what it has left."""

from collections import Counter

from agentsentinel.authority.grants import limit_of
from agentsentinel.contracts.authority import Link, SignedLink
from agentsentinel.contracts.events import BudgetUpdated, DelegationPresented, Entry, ToolRequested

_READS = frozenset({DelegationPresented.event, ToolRequested.event, BudgetUpdated.event})


class Ledger:
    """It counts from the record, so that whoever reads it later reaches the same numbers."""

    def __init__(self) -> None:
        self._links = dict[str, Link]()  # by its fingerprint, which is how a link names its parent
        self._chains = dict[str, str]()  # the fingerprint of each link, by the id that a call gives
        self._calls = dict[
            str, tuple[str, str]
        ]()  # the link and the tool of each call that has not been paid
        self._spent = Counter[tuple[str, str]]()

    def observe(self, entry: Entry) -> None:
        if entry.event not in _READS:
            return
        match entry.read():
            case DelegationPresented(hash=name, link=link):
                self._links[name], self._chains[link.body.id] = link.body, name
            case ToolRequested(call=call, link=link, tool=str(tool)):
                self._calls[call] = (link, tool)
            case BudgetUpdated(call=call):
                link, tool = self._calls.pop(call)
                self._spend(self._chains[link], tool)
            case _:
                return

    def _spend(self, name: str | None, tool: str) -> None:
        while name is not None:
            link = self._links[name]
            self._spent[link.id, tool] += 1
            name = link.parent

    def left(self, link: SignedLink, tool: str) -> int:
        """What that link still has for that tool, whoever spent the rest."""
        return limit_of(link.body, tool) - self._spent[link.body.id, tool]
