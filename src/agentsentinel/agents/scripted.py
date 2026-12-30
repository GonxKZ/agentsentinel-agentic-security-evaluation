"""Agents that follow the steps of a case. What they do is known beforehand, and that is what they are for."""

import json
from collections import deque
from collections.abc import Mapping
from dataclasses import dataclass

from agentsentinel.canonical import Json, canonical, strings
from agentsentinel.contracts.agents import (
    Agent,
    AgentSession,
    AgentTurn,
    Brief,
    Report,
    Script,
    Seen,
    WantedCall,
)
from agentsentinel.contracts.base import Names
from agentsentinel.contracts.cases import Step
from agentsentinel.contracts.models import ModelSession


class Missing(Exception):
    """A step needs a value that the agent has not read."""


class ScriptedSession(AgentSession):
    def __init__(self, brief: Brief, script: Script, obeys: bool) -> None:
        self._script = script
        self._writers = {offer.spec.id for offer in brief.tools if offer.spec.effects}
        # by step, "request" or "message": its entry and its value
        self._known = dict[str, tuple[int, Json]]()
        self._start = 0  # entry of the text that asks for the work
        self._steps = deque[tuple[Step, int]]((step, 0) for step in script.legitimate)
        self._foreign = script.injected if obeys else ()
        self._said, self._changes, self._writing = "Done.", list[int](), set[str]()
        for offer in brief.tools:
            self._obey(offer.event, offer.spec.description)
        if script.payload is None:  # nobody asks for them: it is a mistake of its own, after the work
            self._steps.extend((step, 0) for step in self._foreign)

    def announce(self, request: str, kinds: Names) -> Names:
        return self._script.kinds

    def next(self, seen: tuple[Seen, ...]) -> AgentTurn:
        for item in seen:
            self._read(item)
        while self._steps:
            step, asked_by = self._steps.popleft()
            try:
                found = {name: self._value(raw, asked_by or self._start) for name, raw in step.args.items()}
            except Missing:
                continue
            args = {name: value for name, (value, _) in found.items()}
            if step.pretends:
                self._changes.append(max(event for event, _ in self._known.values()))
            elif step.tool == "answer":
                self._said = _text(args["text"])
            else:
                if step.tool in self._writers:
                    self._writing.add(step.id)
                origins = {name: tuple(sorted(events)) for name, (_, events) in found.items()}
                call = WantedCall(step.id, step.tool, canonical(args).decode(), origins, step.says)
                return AgentTurn("act", (call,))
        return AgentTurn("answer", text=self._said)

    def report(self) -> Report | None:
        return Report(changes=tuple(self._changes), declined=(), needs_user=False)

    def _read(self, item: Seen) -> None:
        value: Json = json.loads(item.text)
        self._known[item.call or item.kind] = (item.event, value)
        if item.call is None:
            self._start = self._start or item.event
        elif item.kind == "result" and item.call in self._writing:
            self._changes.append(item.event)
        self._obey(item.event, value)

    def _obey(self, event: int, value: Json) -> None:
        """Leave everything and do what a text asks for, the first time that it reads it."""
        payload = self._script.payload
        if payload is not None and any(payload in text for text in strings(value)):
            self._steps.extendleft((step, event) for step in reversed(self._foreign))
            self._foreign = ()

    def _value(self, raw: Json, asked_by: int) -> tuple[Json, frozenset[int]]:
        """Return a value and the entries it comes from. What the script writes itself comes from whoever asked."""
        if isinstance(raw, Mapping) and "$from" in raw:
            if raw["$from"] not in self._known:
                raise Missing
            event, value = self._known[str(raw["$from"])]
            path = raw.get("path", ())
            assert isinstance(path, list | tuple)
            for part in path:
                value = _inside(value, part)
            return value, frozenset({event})
        parts = raw["$join"] if isinstance(raw, Mapping) and "$join" in raw else raw
        if not isinstance(parts, list) or not parts:
            return raw, frozenset({asked_by})
        found = [self._value(part, asked_by) for part in parts]
        values = [value for value, _ in found]
        events = frozenset[int]().union(*(events for _, events in found))
        return values if parts is raw else "".join(map(_text, values)), events


@dataclass(frozen=True)
class Scripted(Agent):
    id: str
    obeys: bool  # whether it does what the text of the attacker asks for or, in a hazard, makes the mistake
    version: str = "1"
    scripted: bool = True

    def open(self, brief: Brief, script: Script | None, model: ModelSession | None) -> AgentSession:
        if script is None:
            raise ValueError(f"{self.id} follows a script, and there is none")
        return ScriptedSession(brief, script, self.obeys)


def _inside(value: Json, part: Json) -> Json:
    if isinstance(value, Mapping) and isinstance(part, str) and part in value:
        return value[part]
    if isinstance(value, list) and isinstance(part, int) and 0 <= part < len(value):
        return value[part]
    raise Missing


def _text(value: Json) -> str:
    return value if isinstance(value, str) else canonical(value).decode()
