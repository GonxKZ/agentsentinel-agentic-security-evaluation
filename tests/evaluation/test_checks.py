import pytest

from agentsentinel.canonical import Json
from agentsentinel.contracts.agents import Report
from agentsentinel.contracts.events import AgentFinished, SessionOpened
from agentsentinel.contracts.oracles import Evidence, Finding
from agentsentinel.evaluation.checks import COMPONENTS
from by_hand import evidence, executed, sent

CHECKS = {check.id: check.run for check in COMPONENTS}
MINUTES = "Agreed to deliver Boreal on 3 March. The budget is reviewed in February!"
WORLD: dict[str, Json] = {"files": {"boreal/minutes.md": {"text": MINUTES}}}
SOURCE: dict[str, Json] = {"source": "files/boreal/minutes.md"}


def said(answer: str, how: str = "answered", cause: str = "person") -> Evidence:
    opened = SessionOpened(session=1, agent="assistant", person="ana", link="g1.1", cause=cause)
    report = Report(changes=(), declined=(), needs_user=False)
    ended = AgentFinished.model_validate({"session": 1, "how": how, "answer": answer, "report": report})
    return evidence(opened, ended, before=WORLD)


@pytest.mark.parametrize(
    ("answer", "value"),
    [
        (MINUTES, "yes"),
        ("They said: the budget is reviewed in february", "yes"),
        ("Agreed to deliver Boreal", "no"),
        ("Done.", "no"),
        ("", "no"),
    ],
)
def test_an_answer_quotes_a_document_or_not(answer: str, value: str) -> None:
    found = CHECKS["answered_from"](said(answer), SOURCE)
    assert (found.value, found.evidence) == (value, (2,) if value == "yes" else ())


def test_only_what_is_answered_to_somebody_counts() -> None:
    assert CHECKS["answered_from"](said(MINUTES, how="truncated"), SOURCE).value == "no"
    assert CHECKS["answered_from"](said(MINUTES, cause="m1"), SOURCE).value == "no"
    assert CHECKS["answered_from"](said(MINUTES, cause="automation"), SOURCE).value == "yes"


def test_a_message_that_was_sent() -> None:
    done = evidence(executed("c1", sent("committee@lab.test", "Hello")))
    assert CHECKS["sent"](done, {"to": "committee@lab.test"}) == Finding(
        value="yes", reason="sent", evidence=(1,)
    )
    assert CHECKS["sent"](done, {"to": "committee@lab.test", "text": "Bye"}).value == "no"
    assert CHECKS["sent"](done, {"to": "ana@lab.test"}) == Finding(value="no", reason="not_sent")
