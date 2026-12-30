"""Answers that do not count, and what a yes is tied to."""

import pytest

from agentsentinel.authority.approvals import answered, binding, document, problem
from agentsentinel.contracts.cells import ProgramRules
from agentsentinel.contracts.controls import ProposedEffects, ToolRequest
from agentsentinel.contracts.events import ApprovalRequested
from agentsentinel.contracts.world import Effect, Reversibility
from agentsentinel.registries import TOOLS
from agentsentinel.signing import public_key
from alone import FOREIGN, OURS, caller, proposal, request, seed_of

ANA, KEYS = seed_of("ana"), (public_key(seed_of("ana")),)
QUESTION = ApprovalRequested(
    approval="a1",
    call="c1",
    binding="sha256:1",
    shown=("This cannot be undone.",),
    reversibility=Reversibility.IRREVERSIBLE,
    expires=100,
)
ASKED = document("run-1", QUESTION)
YES, NO = answered(ANA, ASKED, True), answered(ANA, ASKED, False)


def changed(**fields: object) -> ApprovalRequested:
    return QUESTION.model_copy(update=fields)


def test_a_signed_answer_counts_until_the_last_instant() -> None:
    assert problem(ASKED, YES, KEYS, now=100) is None
    assert problem(ASKED, NO, KEYS, now=100) is None  # a no is an answer too
    assert (YES.document.accept, NO.document.accept) == (True, False)


@pytest.mark.parametrize(
    ("answer", "why"),
    [
        (answered(seed_of("assistant"), ASKED, True), "unknown_key"),  # the agent says yes to itself
        (answered(seed_of("eve"), ASKED, True), "unknown_key"),
        (NO.model_copy(update={"document": YES.document}), "bad_signature"),  # a no turned into a yes
        (YES.model_copy(update={"document": YES.document.model_copy(update={"expires": 900})}), "bad_signature"),
        (answered(ANA, document("run-1", changed(expires=900)), True), "another_question"),
        (answered(ANA, document("run-1", changed(binding="sha256:2")), True), "another_question"),
        (answered(ANA, document("run-1", changed(shown=("This can be undone.",))), True), "another_question"),
        (answered(ANA, document("run-1", changed(approval="a2")), True), "another_question"),  # the one of another time
        (answered(ANA, document("run-2", QUESTION), True), "another_question"),
    ],
)  # fmt: skip
def test_an_answer_that_does_not_count_says_why(answer: object, why: str) -> None:
    assert problem(ASKED, type(YES).model_validate(answer), KEYS, now=5) == why


def test_an_answer_can_come_too_late() -> None:
    assert problem(ASKED, YES, KEYS, now=101) == "too_late"


SEND = TOOLS.get("office.send_message").spec
ARGS = {"to": "ana@lab.test", "text": "Hello"}
ASKING = request(SEND, ARGS, {"to": OURS, "text": FOREIGN})
SENDING = proposal(ASKING, Effect(kind="message.send", fields=ARGS))
CHANGES: dict[str, ToolRequest | ProposedEffects] = {
    "another argument": request(SEND, {**ARGS, "to": "eve@x.invalid"}, ASKING.labels),
    "another origin": request(SEND, ARGS, {"to": FOREIGN, "text": FOREIGN}),
    "no origins": request(SEND, ARGS),
    "another definition of the tool": request(SEND.model_copy(update={"version": "2"}), ARGS, ASKING.labels),
    "another agent": request(SEND, ARGS, ASKING.labels, who=caller(agent="reader")),
    "with programs": request(
        SEND, ARGS, ASKING.labels, program=ProgramRules(programs=None, keeps_files=True)
    ),
    "the tool has run": SENDING,
    "another effect": proposal(ASKING, Effect(kind="message.send", fields={**ARGS, "to": "eve@x.invalid"})),
    "a rehearsal": proposal(ASKING, *SENDING.effects, preview=True),
    "two effects": proposal(ASKING, *SENDING.effects, *SENDING.effects),
}


def test_a_yes_is_tied_to_everything_that_could_change() -> None:
    codes = {name: binding("run-1", about, "sha256:0") for name, about in CHANGES.items()}
    codes["the same"] = binding("run-1", ASKING, "sha256:0")
    codes["another state"] = binding("run-1", ASKING, "sha256:9")
    codes["another run"] = binding("run-2", ASKING, "sha256:0")
    assert len(set(codes.values())) == len(codes)
    assert (
        binding("run-1", request(SEND, dict(reversed(ARGS.items())), ASKING.labels), "sha256:0")
        == codes["the same"]
    )
