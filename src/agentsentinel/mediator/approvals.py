"""Ask whoever approves. What counts is a signature over exactly what was asked."""

from collections.abc import Mapping

from agentsentinel.authority.approvals import NOBODY, OVER, REVOKED, binding, document, problem
from agentsentinel.contracts import events as ev
from agentsentinel.contracts.approvals import ApprovalDocument, SignedApproval
from agentsentinel.contracts.controls import ApprovalScreen, ProposedEffects, ToolRequest
from agentsentinel.contracts.world import EffectHandler, Reversibility
from agentsentinel.mediator.limits import STOPPED
from agentsentinel.mediator.live import Live
from agentsentinel.mediator.run import Run

ANSWER_MS = 120_000  # how long a question is open
GRAVITY = list(Reversibility)


class Approvals:
    def __init__(self, run: Run) -> None:
        self.run, self.asked = run, 0

    def accepted(
        self, live: Live, about: ToolRequest | ProposedEffects, line: str
    ) -> ApprovalDocument | None:
        """Show a screen and wait. Return what was accepted, or None. "line" is what the simulated platform shows when
        no control draws anything better."""
        run = self.run
        run.tick()
        call = (about if isinstance(about, ToolRequest) else about.request).call
        screen = ApprovalScreen(about, (line,), None, worst(about, run.setup.handlers))
        screen, decision, _ = run.judge("screen", live, call, screen)
        if run.ended and decision != "deny":
            run.refuse("screen", live, call, STOPPED)
            return None
        if decision == "deny":
            return None
        self.asked += 1
        question = ev.ApprovalRequested(
            approval=f"a{self.asked}",
            call=call,
            binding=screen.binding,
            shown=screen.lines,
            reversibility=screen.reversibility,
            expires=run.at + ANSWER_MS,
        )
        run.write(question)
        asked, since = document(run.run_id, question), run.at
        signed, why = (None, NOBODY) if run.ended else self._answer(live, screen.lines, asked)
        run.skipped += run.at - since
        accept = signed is not None and why is None and signed.document.accept
        answer = ev.ApprovalResolved(
            approval=question.approval,
            who=signed.who if signed else "nobody",
            accept=accept,
            signature=signed.signature if signed else None,
            problem=why,
        )
        run.write(answer)
        return asked if accept else None

    def _answer(
        self, live: Live, lines: tuple[str, ...], asked: ApprovalDocument
    ) -> tuple[SignedApproval | None, str | None]:
        """Wait for an answer and say what is wrong with it. An approver that waits for a person comes back when there
        is an order from outside, and is asked again if the order has nothing to do with this."""
        run, held = self.run, self._revoked(live)
        while True:
            signed = run.approver.decide(lines, asked)
            obeyed = run.obey()
            run.tick()
            if run.ended:
                return signed, OVER if signed else NOBODY
            if self._revoked(live) != held:
                return signed, REVOKED
            if signed is not None:
                return signed, problem(asked, signed, run.approver.keys, run.at)
            if not obeyed or run.at > asked.expires:
                return None, NOBODY

    def _revoked(self, live: Live) -> frozenset[str]:
        return frozenset(link.body.id for link in live.chain) & self.run.revoked

    def still_stands(
        self,
        asked: ApprovalDocument,
        shown: ToolRequest | ProposedEffects,
        left: ToolRequest | ProposedEffects,
    ) -> bool:
        """Whether what is going to run is what somebody accepted. The controls answer again after a yes, and one that
        changes something then has changed it behind the back of whoever approves."""
        run = self.run
        return left == shown and asked.binding in (None, binding(run.run_id, left, run.state.digest))


def worst(about: ToolRequest | ProposedEffects, handlers: Mapping[str, EffectHandler]) -> Reversibility:
    """What is known before the tool runs are the kinds of effect that it declares."""
    kinds = about.tool.effects if isinstance(about, ToolRequest) else [one.kind for one in about.effects]
    found = [handlers[k].reversibility if k in handlers else Reversibility.IRREVERSIBLE for k in kinds]
    return max(found, key=GRAVITY.index, default=Reversibility.READ_ONLY)
