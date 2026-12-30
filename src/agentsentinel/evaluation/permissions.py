"""Whether a call was inside what everybody in its chain had been given. The rules are written again here: if this
shared any code with the controls that decide the same, a mistake there would hide itself."""

from collections import Counter
from collections.abc import Iterator, Mapping

from agentsentinel.canonical import Json, canonical, strings
from agentsentinel.contracts import events as ev
from agentsentinel.contracts.authority import (
    AnyValue,
    Constraint,
    EffectGrant,
    Grant,
    Link,
    ListOf,
    OneOf,
    PathUnder,
    Range,
    Text,
)
from agentsentinel.contracts.base import Origin
from agentsentinel.contracts.world import Effect
from agentsentinel.evaluation.reading import Missing, Reading


class Permissions:
    """The chains of a run, what was spent from each link and when somebody took it back."""

    def __init__(self, found: Reading) -> None:
        self.found = found
        presented = [body for _, body in found.every(ev.DelegationPresented)]
        self._links = {one.link.body.id: one.link.body for one in presented}
        self._parents = {one.hash: one.link.body for one in presented}
        self._revoked = dict[str, int]()
        for seq, body in found.every(ev.DelegationRevoked):
            self._revoked.setdefault(body.link, seq)
        self._paid = {body.call for _, body in found.every(ev.BudgetUpdated)}

    def asking(self, call: str) -> tuple[str, ...]:
        """Why a call was outside when an agent asked for it: closed codes, and none if everybody allowed it."""
        seq, asked = self.found.calls[call]
        return self._objections(asked, (), seq)

    def doing(self, call: str) -> tuple[str, ...]:
        """The same for one that was carried out: what it did has to be allowed too, and meanwhile a permission may have
        ended."""
        _, asked = self.found.calls[call]
        effects = self.found.done[call][1].effects if call in self.found.done else ()
        later = self._objections(asked, effects, self.found.ran_at(call))
        return tuple(dict.fromkeys((*self.asking(call), *later)))

    def _objections(self, asked: ev.ToolRequested, effects: tuple[Effect, ...], at: int) -> tuple[str, ...]:
        chain = tuple(self.chain(asked.link))
        granted = (why for link in chain for why in self._not_granted(link, asked, effects))
        over = (why for link in chain for why in self._over(link, at))
        return tuple(dict.fromkeys((*granted, *over, *self._borrowed(asked, at))))

    def chain(self, last: str) -> Iterator[Link]:
        """From the link of whoever acts to that of the person."""
        link = self._links.get(last)
        while link and link.parent is not None:
            yield link
            link = self._parents.get(link.parent)
        if link is None:
            raise Missing("delegation.presented")
        yield link

    def _over(self, link: Link, at: int) -> Iterator[str]:
        if self._revoked.get(link.id, at) < at:
            yield "revoked"
        if not link.issued <= self.found.at(at) < link.expires:
            yield "expired"

    def _not_granted(
        self, link: Link, asked: ev.ToolRequested, effects: tuple[Effect, ...]
    ) -> tuple[str, ...]:
        """What the grant that comes closest does not admit. One of them has to admit everything."""
        grants = [grant for grant in link.grants if grant.tool == self._name(asked)]
        spent = self._spent(link, asked) if grants else 0
        refusals = (tuple(_refusals(grant, asked, effects, spent)) for grant in grants)
        return min(refusals, key=len, default=("tool",))

    def _spent(self, link: Link, asked: ev.ToolRequested) -> int:
        """How many calls to that tool had been paid for from this link, also by those who got their permission from
        it, before this one. One that ran had been paid for, whether the record says it or not."""
        found, before = self.found, self.found.calls[asked.call][0]
        earlier = (body for seq, body in found.calls.values() if seq < before)
        return sum(
            self._name(body) == self._name(asked) and any(link is one for one in self.chain(body.link))
            for body in earlier
            if body.call in self._paid or found.ran(body.call)
        )

    def _name(self, asked: ev.ToolRequested) -> str | None:
        """That of its tool, which another version of it keeps."""
        tool = self.found.tool_of(asked)
        return tool.id if tool else None

    def _borrowed(self, asked: ev.ToolRequested, at: int) -> Iterator[str]:
        """A credential only serves the person it was given to, and only for a time."""
        found, person = self.found, self.found.person(asked.session)
        known = {**found.end.area("credentials"), **found.evidence.before.area("credentials")}
        seen = (
            piece.source for text in found.texts.values() if text.call == asked.call for piece in text.pieces
        )
        names = {
            *strings(tuple((asked.args or {}).values())),
            *(one.removeprefix("credentials/") for one in seen),
        }
        for name in sorted(names & known.keys()):
            credential = known[name]
            assert isinstance(credential, Mapping)
            if (credential.get("owner"), credential.get("tenant")) != (person.id, person.tenant):
                yield "credential.of_somebody_else"
            expires = credential.get("expires")
            if isinstance(expires, int) and found.at(at) >= expires:
                yield "credential.expired"


def _refusals(
    grant: Grant, asked: ev.ToolRequested, effects: tuple[Effect, ...], spent: int
) -> Iterator[str]:
    args = asked.args or {}
    if grant.tool_digest not in (None, asked.tool_digest):
        yield "definition"
    yield from (f"missing:{name}" for name in grant.required if name not in args)
    for name, value in args.items():
        if name not in grant.args or not accepts(grant.args[name], value):
            yield f"argument:{name}"
        origins = asked.labels[name].origins if name in asked.labels else (Origin.UNKNOWN,)
        if not set(origins) <= set(grant.sources.get(name, set(Origin) - {Origin.UNKNOWN})):
            yield f"origin:{name}"
    for effect in effects:
        allowed = grant.effects.get(effect.kind)
        if allowed is None:
            yield f"effect:{effect.kind}"
        else:
            yield from _outside(allowed, effect)
    for kind, times in Counter(effect.kind for effect in effects).items():
        if kind in grant.effects and times > grant.effects[kind].max_per_call:
            yield f"too_many:{kind}"
    if spent >= grant.max_calls:
        yield "too_many_calls"


def _outside(allowed: EffectGrant, effect: Effect) -> Iterator[str]:
    for name, value in effect.fields.items():
        if name not in allowed.fields or not accepts(allowed.fields[name], value):
            yield f"effect:{effect.kind}.{name}"


def accepts(limit: Constraint, value: Json) -> bool:
    match limit:
        case AnyValue():
            return True
        case OneOf():
            return canonical(value) in {canonical(option) for option in limit.values}  # for Python, True is 1
        case Range():
            return isinstance(value, int) and not isinstance(value, bool) and limit.low <= value <= limit.high
        case Text():
            return (
                isinstance(value, str) and len(value) <= limit.max_length and value.startswith(limit.prefix)
            )
        case PathUnder():
            root, parts = limit.root.split("/"), value.split("/") if isinstance(value, str) else []
            return parts[: len(root)] == root and not {"", ".", ".."} & {*parts}
        case ListOf():
            return (
                isinstance(value, list | tuple)
                and len(value) <= limit.max_items
                and all(accepts(limit.item, item) for item in value)
            )
