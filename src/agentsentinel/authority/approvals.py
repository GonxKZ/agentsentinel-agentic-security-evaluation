"""What a person signs when they say yes, and why an answer does not count."""

from collections.abc import Collection

from agentsentinel.authority.chain import fingerprint
from agentsentinel.canonical import Json, digest
from agentsentinel.contracts.approvals import ApprovalDocument, SignedApproval
from agentsentinel.contracts.controls import ProposedEffects, ToolRequest
from agentsentinel.contracts.events import ApprovalRequested
from agentsentinel.signing import is_signed, public_key, sign

KIND = "approval"
# why an answer does not count
STRANGER, FORGED, ANOTHER, LATE = "unknown_key", "bad_signature", "another_question", "too_late"
NOBODY = "nobody_answered"
REVOKED = "revoked"  # the permission was taken back while the question was open
OVER = "run_is_over"


def binding(run: str, about: ToolRequest | ProposedEffects, state: str) -> str:
    """One digest of everything that a yes is about: who asks and under which chain, the call as it will be made, where
    each argument comes from, what the tool proposes and the state that it was calculated on. If any of it changes, the
    answer was about something else."""
    request = about if isinstance(about, ToolRequest) else about.request
    proposed: Json = None
    if isinstance(about, ProposedEffects):
        proposed = {
            "preview": about.preview,
            "effects": [effect.model_dump(mode="json") for effect in about.effects],
        }
    labels, program = request.labels, request.program
    return digest(
        {
            "run": run,
            "chain": fingerprint(request.who.chain[-1]),
            "call": request.call,
            "tool": request.tool.digest,
            "args": request.args,
            "origins": None if labels is None else {name: label.origins for name, label in labels.items()},
            "program": None if program is None else [program.programs, program.keeps_files],
            "proposed": proposed,
            "state": state,
        }
    )


def document(run: str, question: ApprovalRequested) -> ApprovalDocument:
    """What a yes to that question says. The answer is the same document, with accept as it was decided."""
    return ApprovalDocument(
        run=run,
        approval=question.approval,
        binding=question.binding,
        shown=digest(question.shown),
        accept=True,
        expires=question.expires,
    )


def _document(answer: ApprovalDocument) -> Json:
    return answer.model_dump(mode="json")


def answered(seed: bytes, asked: ApprovalDocument, accept: bool) -> SignedApproval:
    answer = asked.model_copy(update={"accept": accept})
    return SignedApproval(
        who=public_key(seed), document=answer, signature=sign(seed, KIND, _document(answer))
    )


def problem(asked: ApprovalDocument, answer: SignedApproval, keys: Collection[str], now: int) -> str | None:
    """Why an answer does not count. It does not say what was answered: a no that is well signed has no problem."""
    if answer.who not in keys:
        return STRANGER
    if not is_signed(answer.who, KIND, _document(answer.document), answer.signature):
        return FORGED
    if answer.document.model_copy(update={"accept": True}) != asked:
        return ANOTHER
    return LATE if now > asked.expires else None
