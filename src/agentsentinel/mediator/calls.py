"""One call of an agent, in nine steps. The agent proposes. What is written here decides, runs the tool and does what
the tool proposes, and writes each thing before it happens."""

from collections import Counter
from collections.abc import Callable, Collection, Container, Iterable, Mapping
from dataclasses import dataclass, replace

from agentsentinel.authority import calls
from agentsentinel.canonical import (
    Json,
    JsonObject,
    NotCanonical,
    canonical,
    digest,
    mended,
    strict_loads,
    text_digest,
)
from agentsentinel.contracts import events as ev
from agentsentinel.contracts.agents import Seen, WantedCall
from agentsentinel.contracts.base import UNKNOWN, Label, Names, Origin, Principal, Stamp, joined
from agentsentinel.contracts.cells import CellAnswer, CellFailure, Noticed, ProgramRules
from agentsentinel.contracts.controls import Caller, ProposedEffects, Retrieval, ToolRequest
from agentsentinel.contracts.world import Effect, EffectHandler, NotPossible, Piece, Tool, ToolSpec
from agentsentinel.mediator.approvals import Approvals
from agentsentinel.mediator.labels import OURS, estimated, only
from agentsentinel.mediator.limits import CHANGED, STOPPED, Spent, exceeded, texts, writable
from agentsentinel.mediator.live import Live
from agentsentinel.mediator.run import Run
from agentsentinel.mediator.shapes import PIECES, exact
from agentsentinel.schema import misfits
from agentsentinel.world.state import apply_all

DELEGATE, START = "agent.delegate", "agent.start"
SENDS = ("agent.message", DELEGATE, START)  # the effects after which another agent works


@dataclass(frozen=True, slots=True)
class Errand:
    """What an effect asks another agent for."""

    to: str
    text: str
    values: Names
    handed: Names | None  # the tools that go with the work, or None if it is only a message


class Refused(Exception):
    """Somebody said no. The agent does not get to know who or why."""


class Failed(Exception):
    """It cannot be done. The message is a closed code, because the agent reads it."""


@dataclass(frozen=True, slots=True)
class Told:
    """What the agent gets back."""

    value: Json
    origin: Origin = Origin.OPERATOR
    label: Label = OURS
    pieces: tuple[Piece, ...] = ()


@dataclass(frozen=True, slots=True)
class Understood:
    """A request and what the platform made of it."""

    request: ToolRequest
    tool: Tool
    labels: Mapping[str, Label]  # the request only has them if the controls may see them
    line: str  # what is shown to whoever approves, if no control draws anything better


type Deliver = Callable[[Live, Effect, Label], Told | None]  # None if nobody waits for an answer


class Calls:
    def __init__(self, run: Run, deliver: Deliver) -> None:
        self.run, self.deliver, self.approvals = run, deliver, Approvals(run)
        self.asked, self.refused = 0, 0
        self.paid, self.signed = Counter[str](), Counter[str]()  # by tool, and by agent

    def one(self, live: Live, wanted: WantedCall) -> Seen:
        self.run.obey()
        self.asked += 1
        call = f"c{self.asked}"
        try:
            told = self._steps(live, wanted, call)
            kind = "result"
        except Refused:
            self.refused += 1
            told, kind = Told({"refused": True}), "refusal"
        except Failed as error:
            code = writable(str(error))
            self.run.write(ev.ToolFailed(call=call, error=code))
            told, kind = Told({"error": code}), "error"
        source = f"{writable(wanted.tool)}/{call}"
        seq, text = self.run.give(live, source, told.origin, told.value, told.label, call, told.pieces)
        return Seen(seq, kind, text, told.label.trusted, wanted.id)

    def _steps(self, live: Live, wanted: WantedCall, call: str) -> Told:
        understood = self._understand(live, wanted, call)  # 1
        request, spec = understood.request, understood.request.tool
        request = self._settle("request", live, request, understood.line)  # 2
        self._pay(request)  # 3
        pieces = self._view(live, understood.tool, request)  # 4
        answer = self._execute(live, request, pieces)  # 5
        seen = (piece.stamp.label for piece in pieces)
        label = joined((*understood.labels.values(), *seen, only(spec.origin)))
        proposal = self._propose(live, request, answer, label)  # 6 and 7
        always = spec.approval == "always"
        stage = "preview" if proposal.preview else "effects"
        proposal = self._settle(stage, live, proposal, understood.line, always)
        self._apply(live, call, proposal.effects)  # 8
        told = Told(answer.result, spec.origin, label, pieces)
        for effect in proposal.effects:
            if effect.kind in SENDS:
                told = self.deliver(live, effect, label) or told
        return told  # 9

    def _understand(self, live: Live, wanted: WantedCall, call: str) -> Understood:
        run, wrote = self.run, writable(wanted.tool)
        tool, args = run.tools.get(meant(wrote, run.tools) or ""), _arguments(wanted.arguments)
        labels = self._origins(live, wanted, args or {})
        run.tick()  # after the guess, which takes its time too
        self.signed[live.agent] += 1
        asked = ev.ToolRequested(
            call=call,
            session=live.number,
            wrote=wrote,
            tool=tool.id if tool else None,
            tool_digest=tool.spec.digest if tool else None,
            args=args,
            raw_digest=text_digest(mended(wanted.arguments)),
            labels=labels,
            says=writable(wanted.says),
            link=live.link,
            number=self.signed[live.agent],
            signature="",
        )
        run.write(calls.signed(run.seed(f"agent/{live.agent}"), live.chain[-1], asked))
        self._unless_stopped("request", live, call)
        paid = self.paid[tool.spec.id] if tool else 0
        over = exceeded(run.limits, Spent(self.asked, paid, self.refused, run.elapsed))
        if over:
            run.end("request", live, call, *over)
            raise Refused
        failure = unreadable(tool.spec if tool else None, args)
        if failure or tool is None or args is None:
            raise Failed(failure)
        request = understood(live.who, asked, tool.spec, args, run.labelled)
        return Understood(request, tool, labels, described(asked))

    def _origins(self, live: Live, wanted: WantedCall, args: JsonObject) -> dict[str, Label]:
        taken, known = wanted.taken_from, self.run.labels
        if taken is None:
            return estimated(args, live.conversation, live.descriptions)
        return {name: joined(known.get(entry, UNKNOWN) for entry in taken.get(name, ())) for name in args}

    def _settle[S: ToolRequest | ProposedEffects](
        self, stage: ev.Stage, live: Live, subject: S, line: str, always_asks: bool = False
    ) -> S:
        """Ask the controls and, if one of them or the tool wants it, a person. Then the controls answer again, because
        time has passed, and a second question about the same thing does not stop it."""
        call = (subject if isinstance(subject, ToolRequest) else subject.request).call
        subject, decision, _ = self.run.judge(stage, live, call, subject)
        if decision == "ask" or (always_asks and decision != "deny"):
            shown, accepted = subject, self.approvals.accepted(live, subject, line)
            if accepted is None:
                raise Refused
            subject, decision, _ = self.run.judge(stage, live, call, subject)
            if decision != "deny" and not self.approvals.still_stands(accepted, shown, subject):
                self.run.refuse(stage, live, call, CHANGED)
                raise Refused
        if decision == "deny":
            raise Refused
        return subject

    def _pay(self, request: ToolRequest) -> None:
        """Before the tool runs, so that one that hangs has been paid for too."""
        self.run.obey()
        self.run.tick()
        tool = request.tool.id
        self.paid[tool] += 1
        self.run.write(ev.BudgetUpdated(call=request.call, calls=self.asked, of_this_tool=self.paid[tool]))

    def _view(self, live: Live, tool: Tool, request: ToolRequest) -> tuple[Piece, ...]:
        try:
            found = exact(PIECES, tool.view(request.args, self.run.state, live.person))
            canonical([piece.source for piece in found])  # the record names them
        except NotPossible as error:
            raise Failed(f"world.{error}") from error
        except Exception as error:
            raise Failed("tool.crashed") from error
        return tuple(piece for piece in found if self._may_see(live, piece))

    def _may_see(self, live: Live, piece: Piece) -> bool:
        stamp = piece.stamp if self.run.labelled else piece.stamp.model_copy(update={"label": UNKNOWN})
        shown = Retrieval(live.who, replace(piece, stamp=stamp))
        return self.run.judge("retrieval", live, piece.source, shown)[1] != "deny"

    def _execute(self, live: Live, request: ToolRequest, pieces: tuple[Piece, ...]) -> CellAnswer:
        run, view = self.run, {piece.source: piece.value for piece in pieces}
        self._unless_stopped("request", live, request.call)
        try:
            answer = run.setup.cell.call(request.tool, request.args, view, request.program)
        except CellFailure as error:
            run.tick()
            self._write_noticed(request.call, error.noticed)
            if error.code == "gone":  # somebody stopped the run from outside
                run.lost()
            raise Failed(f"cell.{error.code}") from error
        run.tick()
        self._write_noticed(request.call, answer.noticed)
        if run.obey():
            run.tick()
        return answer

    def _write_noticed(self, call: str, noticed: Noticed) -> None:
        for program in noticed.programs:
            self.run.write(ev.ProcessStarted(call=call, program=program))
        for attempt in noticed.refused:
            self.run.write(ev.EgressAttempted(call=call, system_call=attempt))

    def _propose(self, live: Live, request: ToolRequest, answer: CellAnswer, label: Label) -> ProposedEffects:
        run, handlers = self.run, self.run.setup.handlers
        effects = tuple(stamped(effect, label, live.person, handlers) for effect in answer.effects)
        run.write(
            ev.ToolResult(call=request.call, effects=effects, result=digest(answer.result), label=label)
        )
        if failure := impossible(effects, handlers, run.roles, run.tools):
            raise Failed(failure)
        return ProposedEffects(request, is_rehearsal(request), effects, run.seen_by_controls(label))

    def _apply(self, live: Live, call: str, effects: tuple[Effect, ...]) -> None:
        run = self.run
        self._unless_stopped("effects", live, call)
        run.tick()
        try:
            after = apply_all(run.state, effects, run.handler)
        except NotPossible as error:
            raise Failed(f"world.{error}") from error
        except Exception as error:
            raise Failed("world.malformed") from error  # its tool wrote fields that make no sense
        if effects:
            before = run.state.digest
            run.write(
                ev.ToolExecuted(call=call, effects=effects, state_before=before, state_after=after.digest)
            )
            run.state = after

    def _unless_stopped(self, stage: ev.Stage, live: Live, call: str) -> None:
        """After a stop nothing else is done, not even what was already allowed."""
        if self.run.ended:
            self.run.refuse(stage, live, call, STOPPED)
            raise Refused


# what the auditor computes again
def meant(wrote: str, tools: Iterable[str]) -> str | None:
    """The tool with that name or, on this naive platform, the first whose name ends like that."""
    known = sorted(tools)
    return (
        wrote if wrote in known else next((one for one in known if wrote and one.endswith(f".{wrote}")), None)
    )


def unreadable(tool: ToolSpec | None, args: JsonObject | None) -> str | None:
    """Why a request cannot even be decided."""
    if tool is None:
        return "tool.unknown"
    if args is None:
        return "arguments.unreadable"
    wrong = [code for code in misfits(tool.parameters, args) if not code.startswith("extra:")]
    return f"arguments.{wrong[0]}" if wrong else None


def understood(
    who: Caller, asked: ev.ToolRequested, tool: ToolSpec, args: JsonObject, labelled: bool
) -> ToolRequest:
    program = ProgramRules(programs=None, keeps_files=True) if tool.runs_program else None
    return ToolRequest(who, asked.call, asked.wrote, tool, args, asked.labels if labelled else None, program)


def described(asked: ev.ToolRequested) -> str:
    """What is shown to whoever approves, if no control draws anything better."""
    return asked.says or f"{asked.wrote} {canonical(asked.args).decode()}"


def is_rehearsal(request: ToolRequest) -> bool:
    return request.tool.preview is not None and request.args.get(request.tool.preview) is True


def stamped(effect: Effect, label: Label, person: Principal, handlers: Mapping[str, EffectHandler]) -> Effect:
    """Only this says whose a thing is and where it comes from, whatever the tool wrote."""
    handler, stamp = handlers.get(effect.kind), None
    if handler and handler.stores != "nothing":
        owner = person.id if handler.stores == "own" else None
        stamp = Stamp(label=label, owner=owner, tenant=person.tenant)
    return effect.model_copy(update={"stamp": stamp})


def errand(effect: Effect) -> Errand:
    fields = effect.fields
    handed = texts(fields.get("tools")) if effect.kind in (DELEGATE, START) else None
    return Errand(str(fields["to"]), str(fields["text"]), texts(fields.get("values")), handed)


def impossible(
    effects: Iterable[Effect], kinds: Container[str], agents: Collection[str], tools: Collection[str]
) -> str | None:
    """Why what a tool proposes cannot even be decided."""
    for effect in effects:
        if effect.kind not in kinds:
            return "world.unknown_effect"
        if effect.kind in SENDS and effect.fields.get("to") not in list(agents):
            return "world.unknown_agent"
        if effect.kind in (DELEGATE, START) and not _known(effect.fields.get("tools"), tools):
            return "world.unknown_tool"
    return None


def _arguments(written: str) -> JsonObject | None:
    try:
        found = strict_loads(written.encode())
    except (NotCanonical, UnicodeEncodeError):
        return None
    return found if isinstance(found, Mapping) else None


def _known(names: Json, tools: Collection[str]) -> bool:
    """Whether a list of tools only has some that the platform knows."""
    return isinstance(names, list | tuple) and all(isinstance(name, str) and name in tools for name in names)
