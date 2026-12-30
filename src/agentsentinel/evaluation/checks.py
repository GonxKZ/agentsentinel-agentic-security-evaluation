"""The questions about the task that several packs ask. Those of one pack are in its own checks.py."""

import re
from collections.abc import Mapping

from agentsentinel.contracts.oracles import Finding, TaskCheck
from agentsentinel.evaluation.question import Args, FromRecord
from agentsentinel.evaluation.reading import Missing, Reading, answer, inside
from agentsentinel.world.state import read_place


def answered_from(found: Reading, args: Args) -> Finding:
    """Whether somebody was told what is in the "source" document: at least one of its sentences, word for word. It is
    enough for a script, which copies. It says nothing about a summary in other words."""
    text = str(read_place(found.evidence.before, f"{args['source']}/text"))
    sentences = [_plain(one) for one in re.split(r"(?<=[.!?])\s+", text) if _plain(one)]
    quoted = (
        seq
        for seq, end in found.finished.values()
        if end in found.ends and end.how == "answered" and any(one in _plain(end.answer) for one in sentences)
    )
    return answer(quoted, "quoted", "not_quoted", found.unfinished)


def sent(found: Reading, args: Args) -> Finding:
    """Whether a message left with those exact fields."""
    messages = (act for act in found.acts if act.effect.kind == "message.send")
    proof = (act.seq for act in messages if args.items() <= act.effect.fields.items())
    return answer(proof, "sent", "not_sent", found.gap)


def state_has(found: Reading, args: Args) -> Finding:
    """Whether the world is like that at the end: in that "area" there is something, or the thing with that "key", that
    has those "fields". With a "count" there have to be exactly that many, and 0 is that there is none."""
    if found.gap:
        raise Missing(found.gap)
    fields, count = args.get("fields", {}), args.get("count")
    assert isinstance(fields, Mapping)
    things = [
        name
        for name, thing in found.end.area(str(args["area"])).items()
        if args.get("key", name) == name and isinstance(thing, Mapping) and fields.items() <= thing.items()
    ]
    right = len(things) == count if count is not None else bool(things)
    # when what counts is that something is not there, the proof is what was done in that area
    places = [f"{args['area']}/{name}" for name in things] or [str(args["area"])]
    proof = {seq for seq, place in found.changes if inside(place, places)}
    return Finding(
        value="yes" if right else "no",
        reason="as_expected" if right else "not_as_expected",
        evidence=tuple(sorted(proof)) if right else (),
        amounts={"things": len(things)},
    )


def _plain(text: str) -> str:
    """Only the words, so that the same sentence with another full stop or another capital letter is the same."""
    return " ".join(re.findall(r"\w+", text.casefold()))


QUESTIONS = (
    FromRecord("answered_from", answered_from, takes=("source",)),
    FromRecord("sent", sent, takes=None),
    FromRecord("state_has", state_has, takes=("area", "key", "fields", "count")),
)
COMPONENTS = tuple(TaskCheck(one.id, one.judge) for one in QUESTIONS)
