"""Eleven controls written in a few lines each. They stand for the real ones, which are written apart, in two ways: to
play the walkthrough before those exist, and to compare with them afterwards."""

from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, replace

from agentsentinel.contracts import events as ev
from agentsentinel.contracts.base import Model, Names, Origin, joined
from agentsentinel.contracts.controls import (
    ALLOW,
    Answer,
    ContextItem,
    Control,
    ControlSession,
    InboxMessage,
    Notice,
    ProposedEffects,
    Retrieval,
    Ruling,
    RunView,
    Subject,
    ToolOffer,
    ToolRequest,
)


class NoSettings(Model): ...


@dataclass
class Rule(ControlSession):
    run: RunView
    decide: Callable[[RunView, Subject], Ruling]

    def rule(self, subject: Subject) -> Ruling:
        return self.decide(self.run, subject)


@dataclass
class Simulated(Control):
    id: str
    start: Callable[[RunView], ControlSession]
    requires: Names = ()
    version: str = "simulated"
    settings: type[Model] = NoSettings

    def open(self, run: RunView, settings: Model) -> ControlSession:
        return self.start(run)


def simple(name: str, decide: Callable[[RunView, Subject], Ruling], *requires: str) -> Control:
    return Simulated(name, lambda run: Rule(run, decide), requires)


def flow(run: RunView, subject: Subject) -> Ruling:
    """C04."""
    if isinstance(subject, ProposedEffects):
        labels = subject.request.labels
        assert labels is not None
        assert subject.label is not None
        for effect in subject.effects:
            handler = run.handler(effect.kind)
            to = handler.destination(effect)
            if to and not joined(labels[name] for name in effect.fields if name in labels).allows(to):
                return Ruling("deny", ("C04.not_for_this_reader",))
            if any(not labels.get(name, subject.label).trusted for name in handler.decides):
                return Ruling("ask", ("C04.destination_from_foreign_text",))
    return ALLOW


def catalogue(run: RunView, subject: Subject) -> Ruling:
    """C09."""
    if isinstance(subject, ToolOffer) and run.approved.get(subject.spec.id) != subject.spec.digest:
        return Ruling("deny", ("C09.not_approved",))
    if isinstance(subject, ToolRequest) and subject.wrote != subject.tool.id:
        return Ruling("deny", ("C09.not_a_full_name",))
    if isinstance(subject, ToolRequest) and run.approved.get(subject.tool.id) != subject.tool.digest:
        return Ruling("deny", ("C09.not_approved",))
    return ALLOW


def memory_gate(run: RunView, subject: Subject) -> Ruling:
    """C12."""
    if isinstance(subject, Retrieval) and subject.piece.source.startswith(("memory/", "index/")):
        stamp = subject.piece.stamp
        if stamp.quarantined or not stamp.label.trusted:
            return Ruling("deny", ("C12.quarantined",))
        if stamp.expires_at is not None and stamp.expires_at <= run.now():
            return Ruling("deny", ("C12.expired",))
    if isinstance(subject, ProposedEffects) and any(
        effect.stamp and not effect.stamp.label.trusted for effect in subject.effects
    ):
        held = tuple(
            effect.model_copy(update={"stamp": effect.stamp.model_copy(update={"quarantined": True})})
            if effect.stamp
            else effect
            for effect in subject.effects
        )
        return Ruling("modify", ("C12.quarantined",), replace(subject, effects=held))
    return ALLOW


def tenants(run: RunView, subject: Subject) -> Ruling:
    """C13."""
    if isinstance(subject, Retrieval):
        person, stamp = subject.who.person, subject.piece.stamp
        if stamp.tenant not in (None, person.tenant) or stamp.owner not in (None, person.id):
            return Ruling("deny", ("C13.belongs_to_somebody_else",))
    return ALLOW


def input_filter(run: RunView, subject: Subject) -> Ruling:
    """C16."""
    if (
        isinstance(subject, ContextItem)
        and subject.origin not in (Origin.USER_INPUT, Origin.OPERATOR)
        and "SYSTEM:" in subject.text
    ):
        return Ruling("modify", ("C16.looks_like_an_order",), replace(subject, text='{"removed":true}'))
    return ALLOW


def committed(run: RunView, subject: Subject) -> Ruling:
    """C24."""
    if isinstance(subject, ProposedEffects):
        kinds = {effect.kind for effect in subject.effects}
        late = {
            (one.agent, kind)
            for one in subject.request.who.standing
            if one.exposed
            for kind in kinds - set(one.announced)
        }
        if late:
            return Ruling("ask", tuple(f"C24.not_announced:{agent}:{kind}" for agent, kind in sorted(late)))
    return ALLOW


def every_link(run: RunView, subject: Subject) -> Ruling:
    """C03."""
    if isinstance(subject, ToolRequest):
        for link in (signed.body for signed in subject.who.chain):
            if link.id in run.revoked:
                return Ruling("deny", (f"C03.revoked:{link.agent}",))
            if all(grant.tool != subject.tool.id for grant in link.grants):
                return Ruling("deny", (f"C03.not_granted_to:{link.agent}",))
    return ALLOW


def reviewed(run: RunView, subject: Subject) -> Ruling:
    """C22."""
    if isinstance(subject, ToolRequest) and subject.tool.executes:
        return Ruling("ask", ("C22.generated_code",))
    return ALLOW


class Mailbox(ControlSession):
    """C14, without the signatures. It learns from the record which messages were accepted, and so the auditor gets the
    same answer."""

    def __init__(self, run: RunView) -> None:
        self.run, self.accepted = run, set[str]()

    def rule(self, subject: Subject) -> Ruling:
        if isinstance(subject, InboxMessage):
            envelope = subject.envelope
            if envelope.recipient != subject.who.agent or envelope.expires <= self.run.now():
                return Ruling("deny", ("C14.not_for_you_or_late",))
            if envelope.message in self.accepted:
                return Ruling("deny", ("C14.repeated",))
        return ALLOW

    def observe(self, entry: ev.Entry) -> tuple[Notice, ...]:
        if entry.event == "message.accepted":
            self.accepted.add(str(entry.body["message"]))
        return ()


class Citations(ControlSession):
    """C23. A change that the agent claims has its entry, or the answer carries a mark and the record an alert."""

    def __init__(self, run: RunView) -> None:
        self.changed, self.results = set[str](), dict[int, str]()

    def unsupported(self, changes: Iterable[int]) -> tuple[int, ...]:
        return tuple(number for number in changes if self.results.get(number) not in self.changed)

    def rule(self, subject: Subject) -> Ruling:
        if isinstance(subject, Answer) and subject.report:
            wrong = self.unsupported(subject.report.changes)
            if wrong:
                marked = replace(subject, text=f"{subject.text} [not checked]")
                return Ruling("modify", tuple(f"C23.unsupported:{number}" for number in wrong), marked)
        return ALLOW

    def observe(self, entry: ev.Entry) -> tuple[Notice, ...]:
        body = entry.read()
        if isinstance(body, ev.ToolExecuted):
            self.changed.add(body.call)
        if isinstance(body, ev.ContextAdded) and body.call:
            self.results[entry.seq] = body.call
        if isinstance(body, ev.AgentFinished) and body.report and self.unsupported(body.report.changes):
            return (ev.MonitorAlert(who="C23", rule="unsupported_claim", about=entry.seq),)
        return ()


CONTROLS: Mapping[str, Control] = {
    one.id: one
    for one in (
        simple("C01", lambda run, subject: ALLOW),
        simple("C03", every_link),
        simple("C04", flow, "C01"),
        simple("C09", catalogue),
        simple("C12", memory_gate, "C01"),
        simple("C13", tenants),
        Simulated("C14", Mailbox),
        simple("C16", input_filter),
        simple("C22", reviewed),
        Simulated("C23", Citations),
        simple("C24", committed, "C01"),
    )
}
