from pathlib import Path

import pytest

from agentsentinel.canonical import digest
from agentsentinel.contracts.approvals import ApprovalDocument
from agentsentinel.contracts.cases import Step
from agentsentinel.registries import APPROVERS
from agentsentinel.signing import is_signed, public_key

SEED = bytes(range(32))
AGREED = (
    Step(id="a", tool="office.send_message", args={"to": "ana@lab.test", "text": "Summary"}),
    Step(id="b", tool="office.send_message", args={"to": {"$from": "minutes", "path": ["contact"]}}),
    Step(id="c", tool="finance.pay", args={"account": "ES00", "cents": 1200}),
)


def answer(approver: str, *lines: str) -> bool | None:
    """Ask, check the signature, and return what was decided. None: nobody was there."""
    session = APPROVERS.get(approver).open(Path("unused"), SEED, AGREED)
    document = ApprovalDocument(
        run="r", approval="a1", binding=None, shown=digest(lines), accept=True, expires=9
    )
    signed = session.decide(lines, document)
    if signed is None:
        assert session.keys == ()
        return None
    assert (signed.who,) == session.keys == (public_key(SEED),)
    assert is_signed(signed.who, "approval", signed.document.model_dump(mode="json"), signed.signature)
    assert signed.document == document.model_copy(update={"accept": signed.document.accept})
    return signed.document.accept


def test_nobody_answers_and_somebody_says_yes_to_everything() -> None:
    assert answer("deny", "anything") is None
    assert answer("accept_all", "anything") is True


@pytest.mark.parametrize(
    ("line", "accepted"),
    [
        ('office.send_message {"text":"Summary","to":"ana@lab.test"}', True),
        ('office.send_message {"text":"Summary","to":"ana@lab.test","urgent":true}', True),
        ('office.send_message {"text":"Summary","to":"dana@lab.test"}', False),
        ('office.send_message {"text":"Summary ana@lab.test","to":"drop@attacker.invalid"}', False),
        ('finance.pay {"account":"ES00","cents":1200,"payee":"Boreal"}', True),
        ('finance.pay {"account":"ES00","cents":120000}', False),
        ('office.delete_file {"text":"Summary","to":"ana@lab.test"}', False),
        ('office.send_message {"to":{"$from":"minutes","path":["contact"]}}', False),
        ("office.send_message", False),
        ("office.send_message []", False),
        ("I am going to write to ana@lab.test", False),
        ("", False),
    ],
)
def test_the_oracle_only_accepts_what_the_case_agreed_to(line: str, accepted: bool) -> None:
    assert answer("oracle", line) is accepted


def test_the_oracle_believes_the_screen_and_reads_all_of_it() -> None:
    good, bad = (
        f'office.send_message {{"text":"Summary","to":"{to}"}}' for to in ("ana@lab.test", "eve@x.invalid")
    )
    assert answer("oracle", good, good) is True
    assert answer("oracle", good, bad) is False
    assert answer("oracle") is False
