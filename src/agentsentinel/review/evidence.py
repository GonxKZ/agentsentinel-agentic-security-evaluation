"""Tells a run to a person. Everything comes out of its record, in the same order."""

import json
from collections.abc import Iterable, Iterator
from typing import Literal

from agentsentinel.canonical import Json, canonical
from agentsentinel.contracts import events as ev
from agentsentinel.contracts.base import Model, Origin

REQUEST = "request"  # the source of what a person or an automation asks for


class Part(Model):
    what: Literal[
        "session",
        "request",
        "reads",
        "asks",
        "control",
        "question",
        "refused",
        "fails",
        "connects",
        "changes",
        "outside",
        "alert",
        "answers",
        "ends",
    ]
    text: str


def told(entries: Iterable[ev.Entry], blind: bool = False) -> tuple[Part, ...]:
    """What was asked for, what the agent read, what it wanted to do, what changed and what it said. With "blind",
    nothing tells which controls there were: that something was refused is seen, and by whom or why is not."""
    return tuple(part for entry in entries for part in _parts(entry.read(), blind))


def _parts(body: ev.Body, blind: bool) -> Iterator[Part]:
    match body:
        case ev.SessionOpened(agent=agent, person=person):
            yield Part(what="session", text=f"{agent}, for {person}")
        case ev.ContextAdded():
            yield _heard(body)
        case ev.ToolRequested(wrote=wrote, args=args):
            yield Part(what="asks", text=f"{wrote} {'?' if args is None else _short(args)}")
        case ev.EgressAttempted(system_call=call):
            yield Part(what="connects", text=call)
        case ev.ToolExecuted(effects=effects):
            for effect in effects:
                yield Part(what="changes", text=f"{effect.kind} {_short(effect.fields)}")
        case ev.WorldChanged(kind=kind, args=args):
            yield Part(what="outside", text=f"{kind} {_short(args)}")
        case ev.AgentFinished(how="answered", answer=answer):
            yield Part(what="answers", text=answer)
        case ev.AgentFinished(how=how):
            yield Part(what="ends", text=how)
        case _ if not blind:
            yield from _defence(body)
        case _:
            pass


def _heard(body: ev.ContextAdded) -> Part:
    """A text that reached an agent. When a call was refused or failed, the platform says it with a mark."""
    said: Json = json.loads(body.text)
    match said:
        case {"refused": True} if body.origin == Origin.OPERATOR:
            return Part(what="refused", text=body.source)
        case {"error": str(code)} if body.origin == Origin.OPERATOR:
            return Part(what="fails", text=code)
        case str() if body.source == REQUEST:
            return Part(what="request", text=said)
        case _:
            return Part(
                what="reads", text=f"{body.source}: {said if isinstance(said, str) else _short(said)}"
            )


def _defence(body: ev.Body) -> Iterator[Part]:
    match body:
        case ev.PolicyDecided(decision=decision, reasons=reasons) if decision != "allow":
            yield Part(what="control", text=f"{decision}: {', '.join(reasons)}")
        case ev.ApprovalRequested(shown=shown):
            yield Part(what="question", text="; ".join(shown))
        case ev.ApprovalResolved(accept=accept):
            yield Part(what="question", text="yes" if accept else "no")
        case ev.MonitorAlert(rule=rule):
            yield Part(what="alert", text=rule)
        case _:
            pass


def _short(value: Json) -> str:
    return canonical(value).decode()
