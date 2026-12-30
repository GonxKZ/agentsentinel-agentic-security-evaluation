from collections import deque
from collections.abc import Callable, Iterable, Mapping
from pathlib import Path
from typing import cast

import pytest

from agentsentinel.audit.replay import replay
from agentsentinel.canonical import Json, JsonObject
from agentsentinel.contracts import events as ev
from agentsentinel.contracts.authority import AnyValue, Constraint, EffectGrant, Grant
from agentsentinel.contracts.base import Model, Origin
from agentsentinel.contracts.cells import CellAnswer
from agentsentinel.contracts.controls import Control, ControlSession, Notice, Ruling, RunView, Subject
from agentsentinel.contracts.world import Effect, EffectHandler, Reversibility, WorldState
from agentsentinel.world.state import added
from bench import Lab, Played, Turns
from simulated_agents import Talker
from simulated_world import CODE, SimulatedCell, tool
from walkthrough import ALL_TOOLS, HANDLERS, POLICY

FIELDS = ("to", "text", "values", "tools")
LIST: Json = {"type": "array", "items": {"type": "string"}}


class Taped(Control, ControlSession):
    """Keeps what a control is asked and what it answers. Then the auditor has to ask the same, in the same order, and
    it gets the same answers."""

    def __init__(self, control: Control) -> None:
        self.id, self.version, self.settings = control.id, control.version, control.settings
        self.control, self.tape, self.audited = control, deque[tuple[object, object]](), False
        self.different = list[tuple[object, object]]()

    def open(self, run: RunView, settings: Model) -> ControlSession:
        if not self.audited:
            self.session = self.control.open(run, settings)
        return self

    def rule(self, subject: Subject) -> Ruling:
        return self._answer(subject, self.session.rule)

    def observe(self, entry: ev.Entry) -> tuple[Notice, ...]:
        return self._answer(entry, self.session.observe)

    def close(self) -> None:
        if not self.audited:
            self.session.close()

    def _answer[S, T](self, asked: S, answers: Callable[[S], T]) -> T:
        if self.audited:
            before, answer = self.tape.popleft() if self.tape else (None, None)
            if asked != before:
                self.different.append((before, asked))
        else:
            try:
                answer = answers(asked)
            except Exception as error:  # noqa: BLE001
                answer = error
            self.tape.append((asked, answer))
        if isinstance(answer, Exception):
            raise answer
        return cast(T, answer)


class Audited(Lab):
    """Every run is audited when it ends. The mediator and the auditor read the same rules in opposite directions."""

    honest = True  # False: the test does something that no record tells, and the auditor would say so

    def __call__(self, turns: Turns | Talker = (), *controls: Control, **changes: object) -> Played:
        given = cast(Iterable[Control], changes.pop("controls", controls))
        taped = [Taped(control) for control in given]
        played = super().__call__(turns, *taped, **changes)
        if self.honest:
            for one in taped:
                one.audited = True
            found = replay(played.entries, {one.id: one for one in taped}, played.setup.handlers)
            assert [one.different for one in taped if one.different] == []
            assert found == ()
            assert [one.id for one in taped if one.tape] == []
        return played


@pytest.fixture
def lab(tmp_path: Path) -> Audited:
    return Audited(tmp_path)


class HandingOver(EffectHandler):
    reversibility = Reversibility.REVERSIBLE

    def __init__(self, name: str) -> None:
        self.id = name

    def destination(self, effect: Effect) -> str | None:
        return None

    def apply(self, state: WorldState, effect: Effect) -> WorldState:
        return added(state, "mailbox", effect.fields)


def delegate(args: JsonObject, view: JsonObject) -> CellAnswer:
    return CellAnswer({"delegated": True}, (Effect(kind="agent.delegate", fields=args),))


def start(args: JsonObject, view: JsonObject) -> CellAnswer:
    return CellAnswer({"started": True}, (Effect(kind="agent.start", fields=args),))


@pytest.fixture
def handing_over() -> Mapping[str, object]:
    """What a Setup needs to have agents.delegate and agents.start, which are not built here: two tools that hand work
    over, their effects and the permission to use them, that everybody has."""
    kinds = {"agents.delegate": "agent.delegate", "agents.start": "agent.start"}
    tools = {
        name: tool(name, Origin.OPERATOR, None, kind, to="string", text="string", values=LIST, tools=LIST)
        for name, kind in kinds.items()
    }
    free: dict[str, Constraint] = dict.fromkeys(FIELDS, AnyValue())
    grants = tuple(
        Grant(tool=name, args=free, required=FIELDS, effects={kind: EffectGrant(fields=free)})
        for name, kind in kinds.items()
    )
    roles = {
        part: {role: (*own, *grants) for role, own in getattr(POLICY, part).items()}
        for part in ("person_roles", "agent_roles")
    }
    every = {**ALL_TOOLS, **tools}
    return {
        "tools": every,
        "approved": {name: one.spec.digest for name, one in every.items()},
        "handlers": {**HANDLERS, **{kind: HandingOver(kind) for kind in kinds.values()}},
        "cell": SimulatedCell({**CODE, "agents.delegate": delegate, "agents.start": start}),
        "policy": POLICY.model_copy(update=roles),
    }
