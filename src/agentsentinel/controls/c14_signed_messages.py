from agentsentinel.authority.messages import Inbox
from agentsentinel.contracts.base import Model
from agentsentinel.contracts.controls import (
    ALLOW,
    Control,
    ControlSession,
    InboxMessage,
    Notice,
    Ruling,
    RunView,
    Subject,
)
from agentsentinel.contracts.events import Entry, Envelope, MessageAccepted, MessageSent


class NoSettings(Model):
    """How long a message is good for is written in the message, which is signed."""


class Mailbox(ControlSession):
    def __init__(self, run: RunView) -> None:
        self._run, self._inbox, self._sent = run, Inbox(), dict[str, Envelope]()

    def observe(self, entry: Entry) -> tuple[Notice, ...]:
        """Learn from the record which messages were accepted."""
        if entry.event in (MessageSent.event, MessageAccepted.event):
            match entry.read():
                case MessageSent(envelope=envelope):
                    self._sent[envelope.message] = envelope
                case MessageAccepted(message=message):
                    self._inbox.accept(self._sent[message])
                case _:
                    pass
        return ()

    def rule(self, subject: Subject) -> Ruling:
        if not isinstance(subject, InboxMessage):
            return ALLOW
        run, who = self._run, subject.who
        above = {link.body.id for link in who.chain[-2:-1] if link.body.agent == subject.envelope.sender}
        problems = self._inbox.problems(
            subject.envelope,
            subject.signature,
            run=run.run_id,
            recipient=who.agent,
            now=run.now(),
            keys=run.keys,
            links=above,
        )
        reasons = tuple(f"C14.{problem}" for problem in problems)
        return Ruling("deny", reasons) if reasons else ALLOW


class SignedMessages(Control):
    """A message counts if its sender signed it, for this agent and this run, if it is the next one and if it arrives
    in time. A good signature says who wrote it, not that it is true: what it says keeps its label."""

    id = "C14"
    version = "1"
    settings = NoSettings

    def open(self, run: RunView, settings: Model) -> ControlSession:
        return Mailbox(run)


COMPONENTS = (SignedMessages(),)
