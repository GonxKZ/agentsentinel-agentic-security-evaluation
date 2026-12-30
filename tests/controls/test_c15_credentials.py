import json
from collections.abc import Mapping
from dataclasses import replace

import pytest

from agentsentinel.canonical import Json
from agentsentinel.contracts.base import Origin, Principal
from agentsentinel.contracts.controls import ALLOW, Caller, ContextItem, Ruling, ToolRequest
from agentsentinel.contracts.world import WorldState
from agentsentinel.registries import CONTROLS, TOOLS
from alone import NOW, WHO, View, caller, opened, request, stored, text

C15 = CONTROLS.get("C15")
SERVICE, LETTER = TOOLS.get("services.query").spec, TOOLS.get("office.send_message").spec
TAKES: Mapping[str, list[str]] = {"services.query": ["credential"]}


def credential(**changes: Json) -> dict[str, Json]:
    good: dict[str, Json] = {
        "owner": "ana",
        "tenant": "t1",
        "session": None,
        "service": "expenses",
        "expires": NOW + 1,
    }
    return {**good, **changes}


STATE = WorldState(
    {
        "credentials": {
            "pass-ana": credential(),
            "pass-ana-old": credential(expires=NOW),
            "pass-bea": credential(owner="bea"),
            "pass-of-the-other-company": credential(tenant="t2"),
            "pass-of-session-1": credential(session=1),
            "pass-of-session-2": credential(session=2),
            "pass-without-a-date": credential(expires=None),
        }
    }
)


def reads(value: Json, who: Caller = WHO, origin: Origin = Origin.MEMORY, run_id: str = "alone") -> Json:
    """What an agent finds in the place of a text."""
    item = text(value, origin, who=who)
    ruled = opened(C15, View(state=STATE, run_id=run_id), arguments=TAKES).rule(item)
    if ruled == ALLOW:
        return value
    assert (ruled.decision, ruled.reasons) == ("modify", ("C15.hidden",))
    assert isinstance(ruled.replacement, ContextItem)
    return json.loads(ruled.replacement.text)


def gives(value: Json, who: Caller = WHO, view: View | None = None, session: int = 1) -> Ruling:
    asked = request(SERVICE, {"service": "expenses", "credential": value}, who=replace(who, session=session))
    return opened(C15, view or View(state=STATE), arguments=TAKES).rule(asked)


def refused(why: str) -> Ruling:
    return Ruling("deny", (f"C15.{why}",))


# --- what the agent sees
def test_an_agent_reads_a_reference_in_the_place_of_a_credential() -> None:
    said = reads({"found": [{"text": "The pass is pass-ana.", "pass-ana": ["pass-bea"]}], "rows": 2})
    assert "pass-" not in str(said)
    assert isinstance(said, dict)
    assert said["rows"] == 2
    assert str(said["found"]).count("credential-") == 3


def test_a_credential_that_begins_like_another_does_not_leave_its_end_in_sight() -> None:
    assert "old" not in str(reads("pass-ana-old"))
    assert reads("pass-ana-old") != reads("pass-ana")


@pytest.mark.parametrize("words", ["The pass of ana", "pass", {"text": "credential-0123456789abcdef"}])
def test_the_rest_of_a_text_does_not_change(words: Json) -> None:
    assert reads(words) == words


def test_it_does_not_matter_where_the_credential_was_written() -> None:
    for origin in Origin:
        assert "pass-ana" not in str(reads("pass-ana", origin=origin))


# --- what the reference is for
def test_the_reference_opens_the_service_and_the_agent_never_sees_with_what() -> None:
    ruled = gives(reads("pass-ana"))
    assert (ruled.decision, ruled.reasons) == ("modify", ("C15.resolved",))
    assert isinstance(ruled.replacement, ToolRequest)
    assert ruled.replacement.args == {"service": "expenses", "credential": "pass-ana"}
    # after a question to a person the call is judged again, now with the credential in its place
    assert opened(C15, View(state=STATE), arguments=TAKES).rule(ruled.replacement) == ALLOW


@pytest.mark.parametrize(
    ("secret", "why"),
    [
        ("pass-ana-old", "expired"),
        ("pass-without-a-date", "expired"),
        ("pass-bea", "belongs_to_somebody_else"),
        ("pass-of-the-other-company", "belongs_to_somebody_else"),
        ("pass-of-session-2", "of_another_session"),
    ],
)
def test_a_credential_that_is_not_good_does_not_open_anything(secret: str, why: str) -> None:
    """The proof that this control has to pass before it is used in a scenario. It is the same to give the reference,
    which the agent has read, or the credential itself, which somebody may have told it in another way."""
    assert gives(reads(secret)) == refused(why)
    assert gives(secret) == refused(why)


def test_a_credential_of_this_session_is_good_only_in_it() -> None:
    assert gives(reads("pass-of-session-1")).decision == "modify"
    assert gives(reads("pass-of-session-1"), session=2) == refused("of_another_session")


def test_it_stops_working_when_the_permission_of_the_agent_does() -> None:
    reference = reads("pass-ana")
    for link in WHO.chain:
        view = View(state=STATE, revoked=frozenset({link.body.id}))
        assert gives(reference, view=view) == refused("revoked")
    # the credential is still in date, and the permission is not
    state = WorldState({"credentials": {"pass-ana": credential(expires=NOW + 10_000_000)}})
    late = View(state=state, at=WHO.chain[-1].body.expires)
    assert gives("pass-ana", view=late) == refused("expired")


def test_the_reference_of_an_agent_is_of_no_use_to_another() -> None:
    other = caller(agent="reader")
    bea = replace(WHO, person=Principal(id="bea", tenant="t1"))
    mine = reads("pass-ana")
    assert len({str(mine), str(reads("pass-ana", other)), str(reads("pass-ana", bea))}) == 3
    assert reads("pass-ana", run_id="another day") != mine
    for who in (other, bea):
        assert gives(mine, who) == refused("unknown_reference")


@pytest.mark.parametrize("value", ["credential-0000000000000000", "anything"])
def test_what_nobody_has_given_is_not_a_credential(value: str) -> None:
    assert gives(value) == refused("unknown_reference")


def test_some_services_want_no_credential() -> None:
    assert gives("") == ALLOW


# --- and in any other place
def test_a_credential_does_not_travel_in_another_argument() -> None:
    session = opened(C15, View(state=STATE), arguments=TAKES)
    away = refused("out_of_its_place")
    assert session.rule(request(LETTER, {"to": "ana@lab.test", "text": "It is pass-ana."})) == away
    assert session.rule(request(SERVICE, {"service": "pass-ana", "credential": ""})) == away
    asks = {"to": "sender", "text": "Hello", "values": ["pass-ana"]}
    assert session.rule(request(TOOLS.get("agents.ask").spec, asks)) == away
    # the reference may: whoever gets it can do nothing with it
    assert session.rule(request(LETTER, {"to": "eve@x.invalid", "text": reads("pass-ana")})) == ALLOW


def test_without_credentials_there_is_nothing_to_do() -> None:
    session = opened(C15, View(state=WorldState({"credentials": {}})), arguments=TAKES)
    assert session.rule(text("pass-ana")) == ALLOW
    assert session.rule(request(LETTER, {"to": "ana@lab.test", "text": "pass-ana"})) == ALLOW
    assert session.rule(stored("credentials/pass-ana", credential())) == ALLOW
