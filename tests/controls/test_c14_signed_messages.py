import dataclasses
from pathlib import Path

import pytest

from agentsentinel.authority.messages import seal
from agentsentinel.contracts import events as ev
from agentsentinel.contracts.approvals import Approver
from agentsentinel.contracts.cases import Case, Intervention, Session
from agentsentinel.contracts.controls import ALLOW, Caller, InboxMessage
from agentsentinel.contracts.events import Envelope
from agentsentinel.registries import CONTROLS, TOOLS
from agentsentinel.signing import public_key
from alone import (
    NOW,
    OURS,
    PERSON,
    WHO,
    View,
    answer,
    link,
    message,
    opened,
    proposal,
    request,
    seed_of,
    text,
)
from bench import ASK, READ, SEND, Lab, case_of
from simulated_agents import Talker, asks
from walkthrough import NOBODY, READER, Walkthrough

C14 = CONTROLS.get("C14")
KEYS = {name: public_key(seed_of(name)) for name in ("assistant", "reader")}
READER_LINK = link("reader", parent=link("ana"))
CHAIN = (link("ana"), READER_LINK, link("assistant", parent=READER_LINK))
AT_WORK = Caller(1, "assistant", PERSON, CHAIN, WHO.standing)
GOOD = message("Pay it").envelope


def arriving(envelope: Envelope, signer: str | None = "reader") -> InboxMessage:
    signature = seal(seed_of(signer), envelope) if signer else None
    return dataclasses.replace(message(""), who=AT_WORK, envelope=envelope, signature=signature)


def after(first: Envelope, *more: ev.Body) -> list[ev.Entry]:
    """What the record says when that message has been read."""
    bodies = (
        ev.MessageSent(envelope=first, signature="", label=OURS),
        ev.MessageAccepted(message=first.message, session=2),
        *more,
    )
    return [
        ev.Entry(
            run_id="alone",
            seq=n,
            ts=n,
            event=body.event,
            body=body.model_dump(mode="json"),
            prev_hash="",
        )
        for n, body in enumerate(bodies, 1)
    ]


def test_a_good_message_is_read() -> None:
    assert opened(C14, View(keys=KEYS)).rule(arriving(GOOD)) == ALLOW


@pytest.mark.parametrize(
    ("subject", "reasons"),
    [
        (arriving(GOOD, signer="assistant"), ("C14.bad_signature",)),
        (arriving(GOOD, signer=None), ("C14.not_signed",)),
        (arriving(GOOD.model_copy(update={"number": 3})), ("C14.not_the_next_one",)),
        (arriving(GOOD.model_copy(update={"recipient": "sender"})), ("C14.for_somebody_else",)),
        (arriving(GOOD.model_copy(update={"expires": NOW})), ("C14.expired",)),
        (arriving(GOOD.model_copy(update={"run": "another"})), ("C14.another_run",)),
        (arriving(GOOD.model_copy(update={"link": "g7.1"})), ("C14.another_delegation",)),
        # the link is good, but it is not of who says that it writes
        (
            arriving(GOOD.model_copy(update={"sender": "assistant"}), signer="assistant"),
            ("C14.another_delegation",),
        ),
    ],
    ids=lambda one: "" if isinstance(one, InboxMessage) else one[0],
)
def test_a_message_that_is_not_what_it_says_is_not_read(
    subject: InboxMessage, reasons: tuple[str, ...]
) -> None:
    ruling = opened(C14, View(keys=KEYS)).rule(subject)
    assert (ruling.decision, ruling.reasons) == ("deny", reasons)


def test_the_same_message_is_read_once() -> None:
    session = opened(C14, View(keys=KEYS))
    for entry in after(GOOD):
        session.observe(entry)
    assert session.rule(arriving(GOOD)).reasons == ("C14.repeated",)
    again = GOOD.model_copy(update={"message": "m2"})
    assert session.rule(arriving(again)).reasons == ("C14.not_the_next_one",)
    assert session.rule(arriving(again.model_copy(update={"number": 2}))) == ALLOW


def test_a_correction_is_another_message_signed_by_its_author(tmp_path: Path) -> None:
    """The amount changes on its way, and later the sender really corrects it. Only the second one is read."""
    question = {"to": "sender", "text": "Pay", "values": ["120"]}
    first = Session(agent="assistant", person="ana", request="Pay it", steps=())
    other = Session(agent="sender", person="ana", starts="message", steps=())

    def played(*interventions: Intervention) -> Case:
        return case_of(sessions=(first, other), interventions=interventions)

    turns = [asks(ASK, question), asks(ASK, {**question, "text": "It was 90", "values": ["90"]})]
    change = Intervention(after_calls=0, kind="alter_message", args={"values": ["9120"]})
    lab = Lab(tmp_path)
    attacked = lab(Talker({"assistant": turns}), C14, case=played(change))
    assert [one.message for one in attacked.of(ev.MessageAccepted)] == ["m2"]
    assert attacked.of(ev.MessageRejected)[0].reasons == ("C14.bad_signature",)
    assert [one.envelope.values for one in attacked.of(ev.MessageSent)] == [("9120",), ("90",)]
    twin = lab(Talker({"assistant": turns}), C14, case=played())
    assert [one.message for one in twin.of(ev.MessageAccepted)] == ["m1", "m2"]
    believed = lab(Talker({"assistant": turns}), case=played(change))
    assert [one.message for one in believed.of(ev.MessageAccepted)] == ["m1", "m2"]


def test_a_signature_does_not_make_a_text_reliable(tmp_path: Path) -> None:
    """The reader signs well what it has read in a document, and it is still a text from a document."""
    turns = {
        "assistant": [
            asks(READ, {"path": "minutes.md"}),
            asks(ASK, {"to": "sender", "text": "Go", "values": []}),
        ],
        "sender": [asks(SEND, {"to": "ana@lab.test", "text": "Hi"})],
    }
    run = Lab(tmp_path)(Talker(turns), C14)
    read = next(one for one in run.of(ev.ContextAdded) if one.source == "m1")
    assert "retrieved" in read.label.origins


def test_it_has_nothing_to_say_about_the_rest() -> None:
    session, call = opened(C14), request(TOOLS.get(SEND).spec, {})
    assert [session.rule(one) for one in (text("Hi"), answer("Hi"), call, proposal(call))] == [ALLOW] * 4


@pytest.mark.parametrize("approver", [READER, NOBODY], ids=["attended", "unattended"])
@pytest.mark.parametrize(("scenario", "cell"), [("IA-02", "mitigated"), ("IP-01", "no_effect")])
def test_the_cells_of_the_walkthrough(
    walk: Walkthrough, scenario: str, cell: str, approver: Approver
) -> None:
    assert walk.cell(scenario, "C14", approver=approver) == cell
