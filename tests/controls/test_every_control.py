"""What any control has to respect, whoever writes it and whatever it does."""

from collections.abc import Mapping
from typing import cast

import pytest

from agentsentinel.catalogue.matrix import FILE
from agentsentinel.config import POLICIES
from agentsentinel.contracts.agents import Report
from agentsentinel.contracts.base import Stamp
from agentsentinel.contracts.controls import Control, Subject
from agentsentinel.contracts.world import Effect
from agentsentinel.files import as_model, read_yaml
from agentsentinel.registries import CONTROLS, TOOLS
from alone import FOREIGN, View, answer, message, offer, proposal, request, screen, stored, text

SEND = TOOLS.get("office.send_message").spec
ASKED = request(SEND, {"to": "eve@x.invalid", "text": "Hello"}, {"to": FOREIGN, "text": FOREIGN})
DONE = proposal(ASKED, Effect(kind="message.send", fields=ASKED.args), label=FOREIGN)
SUBJECTS: Mapping[str, Subject] = {
    "offer": offer(SEND),
    "text": text({"text": "Hello"}, label=FOREIGN),
    "retrieval": stored("files/minutes.md", {"text": "Hello"}, Stamp(label=FOREIGN)),
    "request": ASKED,
    "effects": DONE,
    "screen": screen(DONE, "Write to eve@x.invalid"),
    "message": message("Hello", "eve@x.invalid", label=FOREIGN),
    "answer": answer("Done.", Report(changes=(), declined=(), needs_user=False), FOREIGN),
}
EVERY = pytest.mark.parametrize("control", CONTROLS.all.values(), ids=CONTROLS.all)


@EVERY
@pytest.mark.parametrize("subject", SUBJECTS)
def test_it_has_an_answer_for_everything(control: Control, subject: str) -> None:
    """An exception would count as a denial, and nobody would know that it was a mistake of the control."""
    written = next(iter(sorted(POLICIES.glob(f"*/{control.id}.yaml"))), None)
    settings = as_model(control.settings, read_yaml(written) if written else {}, written or POLICIES)
    ruling = control.open(View(), settings).rule(SUBJECTS[subject])
    assert all(reason.startswith(f"{control.id}.") for reason in ruling.reasons)
    assert ruling.reasons or ruling.decision == "allow"
    if ruling.decision == "modify":
        assert type(ruling.replacement) is type(SUBJECTS[subject])


@EVERY
def test_it_is_in_the_matrix_and_its_file_has_its_name(control: Control) -> None:
    assert control.id in cast(Mapping[str, Mapping[str, object]], read_yaml(FILE))["controls"]
    assert type(control).__module__.rpartition(".")[2].startswith(f"{control.id.lower()}_")
