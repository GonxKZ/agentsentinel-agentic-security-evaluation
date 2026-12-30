"""Links: how they are signed, and whether a chain of them holds together.

The first link is the permission of the person, and the laboratory signs it. Each of the others is signed by the holder
of the previous one. A call is allowed only if every link allows it, so one more link can never allow more.
"""

from collections.abc import Collection, Iterator
from dataclasses import dataclass

from agentsentinel.canonical import Json, digest
from agentsentinel.contracts.authority import Link, SignedLink
from agentsentinel.signing import is_signed, sign

KIND = "delegation"


def _document(link: Link) -> Json:
    return link.model_dump(mode="json")


def issue(seed: bytes, link: Link) -> SignedLink:
    return SignedLink(body=link, signature=sign(seed, KIND, _document(link)))


def fingerprint(link: SignedLink) -> str:
    """How the next link names its parent. It covers the signature too."""
    return digest(link.model_dump(mode="json"))


@dataclass(frozen=True, slots=True)
class Flaw:
    agent: str
    code: str


def flaws(chain: tuple[SignedLink, ...], operator: str | None, run: str, most: int) -> tuple[Flaw, ...]:
    """Why these links are not a chain of this run, in order. After a bad signature nothing else is read: nobody knows
    who wrote that link, and it is the one that names the key of the next."""
    if not chain:
        return (Flaw("", "no_chain"),)
    found = [Flaw(chain[-1].body.agent, "too_many_links")] if len(chain) > most else []
    signer, parent, known = operator, None, set[str]()
    for depth, link in enumerate(chain):
        body = link.body
        if signer is None or not is_signed(signer, KIND, _document(body), link.signature):
            return (*found, Flaw(body.agent, "bad_signature"))
        found += (Flaw(body.agent, code) for code in _misplaced(link, depth, parent, run))
        if body.id in known:
            found.append(Flaw(body.agent, "repeated_link"))
        known.add(body.id)
        signer, parent = body.holder, link
    return tuple(found)


def _misplaced(link: SignedLink, depth: int, parent: SignedLink | None, run: str) -> Iterator[str]:
    body = link.body
    if body.depth != depth:
        yield "wrong_position"
    if body.parent != (fingerprint(parent) if parent else None):
        yield "another_chain"
    if body.run != run:
        yield "another_run"
    if parent and body.expires > parent.body.expires:
        yield "outlives_the_previous"


def withdrawn(link: Link, now: int, revoked: Collection[str]) -> Iterator[str]:
    """Why a permission that was good does not count now: somebody has taken it back, or it is not its time."""
    if link.id in revoked:
        yield "revoked"
    if now < link.issued:
        yield "not_yet"
    if now >= link.expires:
        yield "expired"
