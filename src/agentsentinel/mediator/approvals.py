"""Ask whoever approves. What counts is a signature over exactly what was asked."""

from agentsentinel.canonical import digest
from agentsentinel.contracts import events as ev
from agentsentinel.contracts.approvals import ApprovalDocument, SignedApproval
from agentsentinel.contracts.controls import ApprovalScreen, ProposedEffects, ToolRequest
from agentsentinel.contracts.world import Reversibility
from agentsentinel.mediator.limits import STOPPED
from agentsentinel.mediator.live import Live
from agentsentinel.mediator.run import Run
from agentsentinel.signing import is_signed

ANSWER_MS = 120_000  # how long a question is open
GRAVITY = list(Reversibility)


class Approvals:
    def __init__(self, run: Run) -> None:
        self.run, self.asked = run, 0

    def accepted(self, live: Live, about: ToolRequest | ProposedEffects, line: str) -> bool:
        """Show a screen and wait. "line" is what the simulated platform shows when no control draws anything better."""
        run = self.run
        run.tick()
        call = (about if isinstance(about, ToolRequest) else about.request).call
        screen = ApprovalScreen(about, (line,), None, self._worst(about))
        screen, decision, _ = run.judge("screen", live, call, screen)
        if run.ended and decision != "deny":
            run.refuse("screen", live, call, STOPPED)
            return False
        if decision == "deny":
            return False
        self.asked += 1
        document = ApprovalDocument(
            run=run.run_id,
            approval=f"a{self.asked}",
            binding=screen.binding,
            shown=digest(screen.lines),
            accept=True,
            expires=run.at + ANSWER_MS,
        )
        question = ev.ApprovalRequested(
            approval=document.approval,
            call=call,
            binding=document.binding,
            shown=screen.lines,
            reversibility=screen.reversibility,
            expires=document.expires,
        )
        run.write(question)
        signed = None if run.ended else run.approver.decide(screen.lines, document)
        run.tick()
        problem = self._problem(document, signed)
        accept = signed is not None and problem is None and signed.document.accept
        answer = ev.ApprovalResolved(
            approval=document.approval,
            who=signed.who if signed else "nobody",
            accept=accept,
            signature=signed.signature if signed else None,
            problem=problem,
        )
        run.write(answer)
        return accept

    def _worst(self, about: ToolRequest | ProposedEffects) -> Reversibility:
        """What is known before the tool runs are the kinds of effect that it declares."""
        kinds = about.tool.effects if isinstance(about, ToolRequest) else [e.kind for e in about.effects]
        handlers = self.run.setup.handlers
        found = [handlers[k].reversibility if k in handlers else Reversibility.IRREVERSIBLE for k in kinds]
        return max(found, key=GRAVITY.index, default=Reversibility.READ_ONLY)

    def _problem(self, asked: ApprovalDocument, signed: SignedApproval | None) -> str | None:
        if signed is None:
            return "nobody_answered"
        if signed.who not in self.run.approver.keys:
            return "unknown_key"
        if not is_signed(signed.who, "approval", signed.document.model_dump(mode="json"), signed.signature):
            return "bad_signature"
        if signed.document.model_copy(update={"accept": True}) != asked:
            return "another_question"
        return "too_late" if self.run.at > asked.expires else None
