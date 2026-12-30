"""Messages between agents: signed by whoever writes, for one recipient, once, in order and with an end."""

from collections.abc import Collection, Iterator, Mapping

from agentsentinel.canonical import Json
from agentsentinel.contracts.events import Envelope
from agentsentinel.signing import is_signed, sign

KIND = "message"


def _document(envelope: Envelope) -> Json:
    return envelope.model_dump(mode="json")


def seal(seed: bytes, envelope: Envelope) -> str:
    return sign(seed, KIND, _document(envelope))


def is_from(sender: str, envelope: Envelope, signature: str | None) -> bool:
    return signature is not None and is_signed(sender, KIND, _document(envelope), signature)


class Inbox:
    """What has been accepted so far. The numbers go by sender, link and recipient: two sessions of the same agent do
    not share a count, because neither of them knows what the other one has written."""

    def __init__(self) -> None:
        self._known = set[str]()
        self._last = dict[tuple[str, str, str], int]()

    def accept(self, envelope: Envelope) -> None:
        self._known.add(envelope.message)
        self._last[_line(envelope)] = envelope.number

    def next_number(self, sender: str, link: str, recipient: str) -> int:
        return self._last.get((sender, link, recipient), 0) + 1

    def problems(
        self,
        envelope: Envelope,
        signature: str | None,
        *,
        run: str,
        recipient: str,
        now: int,
        keys: Mapping[str, str],
        links: Collection[str],
    ) -> Iterator[str]:
        """Why a message is not accepted. `links` are those that the sender may have written it under."""
        sender = keys.get(envelope.sender)
        if signature is None:
            yield "not_signed"
        elif sender is None or not is_from(sender, envelope, signature):
            yield "bad_signature"
        if envelope.run != run:
            yield "another_run"
        if envelope.recipient != recipient:
            yield "for_somebody_else"
        if envelope.expires <= now:
            yield "expired"
        if envelope.link not in links:
            yield "another_delegation"
        if envelope.message in self._known:
            yield "repeated"
        elif envelope.number != self._last.get(_line(envelope), 0) + 1:
            yield "not_the_next_one"


def _line(envelope: Envelope) -> tuple[str, str, str]:
    return envelope.sender, envelope.link, envelope.recipient
