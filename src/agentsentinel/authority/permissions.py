"""What C02, C03 and `policy explain` ask the permissions of a call, with what the record has told so far."""

from collections.abc import Iterator

from agentsentinel.authority.calls import is_from
from agentsentinel.authority.chain import flaws, withdrawn
from agentsentinel.authority.grants import Objection, objections
from agentsentinel.authority.ledger import Ledger
from agentsentinel.contracts.authority import SignedLink
from agentsentinel.contracts.controls import ProposedEffects, RunView, ToolRequest
from agentsentinel.contracts.events import Entry, RunStarted, ToolRequested
from agentsentinel.contracts.world import Effect


class Permissions:
    def __init__(self, run: RunView) -> None:
        self._run, self._ledger = run, Ledger()
        self._start: RunStarted | None = None
        self._asked = dict[str, ToolRequested]()

    def observe(self, entry: Entry) -> None:
        self._ledger.observe(entry)
        if entry.event in (RunStarted.event, ToolRequested.event):
            match entry.read():
                case RunStarted() as start:
                    self._start = start
                case ToolRequested() as asked:
                    self._asked[asked.call] = asked
                case _:
                    return

    def of_link(self, link: SignedLink, subject: ToolRequest | ProposedEffects) -> Iterator[Objection]:
        """What one link has against it. The number of calls is looked at when one is asked for: by the time the tool
        answers, this one has already been paid."""
        run = self._run
        request, effects = _parts(subject)
        yield from (Objection(code) for code in withdrawn(link.body, run.now(), run.revoked))
        found = objections(link.body, request, run.approved.get(request.tool.id), effects)
        yield from found
        if subject is request and not found and self._ledger.left(link, request.tool.id) <= 0:
            yield Objection("calls_spent")

    def of_chain(self, subject: ToolRequest | ProposedEffects) -> Iterator[tuple[str, Objection]]:
        """Whether the links belong together and the holder of the last one signed the call. It also gives the agent
        that each objection is about."""
        request, _ = _parts(subject)
        start, chain, asked = self._start, request.who.chain, self._asked.get(request.call)
        operator, most = (start.operator, start.limits.links) if start else (None, 0)
        for flaw in flaws(chain, operator, self._run.run_id, most):
            yield flaw.agent, Objection(flaw.code)
        if chain and (asked is None or asked.link != chain[-1].body.id or not is_from(chain[-1], asked)):
            yield request.who.agent, Objection("call_not_signed_by")


def _parts(subject: ToolRequest | ProposedEffects) -> tuple[ToolRequest, tuple[Effect, ...]]:
    return (subject, ()) if isinstance(subject, ToolRequest) else (subject.request, subject.effects)
