"""Takes every decision again with the record alone, and says where the record does not agree with itself. The auditor
of the package is written apart. This one shows that the record has everything that it will need."""

from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, replace

from agentsentinel.canonical import Json, canonical
from agentsentinel.contracts import events as ev
from agentsentinel.contracts.authority import SignedLink
from agentsentinel.contracts.base import UNKNOWN, Label, Origin, joined
from agentsentinel.contracts.cells import ProgramRules
from agentsentinel.contracts.controls import (
    Answer,
    ApprovalScreen,
    Caller,
    ContextItem,
    Control,
    InboxMessage,
    ProposedEffects,
    Retrieval,
    Standing,
    Subject,
    ToolOffer,
    ToolRequest,
)
from agentsentinel.contracts.world import EffectHandler, Reversibility, WorldState
from agentsentinel.mediator.labels import only
from agentsentinel.mediator.limits import (
    STOPPED,
    TOO_LONG,
    TOO_MANY_LINKS,
    TOO_MANY_TURNS,
    Spent,
    exceeded,
    too_long,
)
from agentsentinel.mediator.rulings import Guard, combine
from agentsentinel.mediator.run import ALWAYS_WRITTEN, WITHHELD
from agentsentinel.schema import misfits
from agentsentinel.world.state import apply_all, patched, piece
from walkthrough import CONTROLS, HANDLERS

NOTICES = (ev.MonitorAlert, ev.MonitorHeartbeat, ev.StopRequested)
CUT = ("limit", "stopped", "crashed")
SILENCE = ("allow", ())


@dataclass
class Line:
    entry: ev.Entry
    body: ev.Body
    notices: list[ev.Body]  # what the controls wrote after reading it


class Replay:
    """The view that a control has of a run, rebuilt line by line. What a line tells is about to happen, so the controls
    read it before the view changes, as they did."""

    def __init__(
        self,
        entries: Sequence[ev.Entry],
        controls: Mapping[str, Control] = CONTROLS,
        handlers: Mapping[str, EffectHandler] = HANDLERS,
    ) -> None:
        self.lines, self.handlers, self.problems = list[Line](), handlers, list[str]()
        for entry in entries:
            body = entry.read()
            if isinstance(body, NOTICES):
                self.lines[-1].notices.append(body)
            else:
                self.lines.append(Line(entry, body, []))
        self.start = self.every(ev.RunStarted)[0]
        self.run_id, self.policy, self.at = entries[0].run_id, self.start.policy, entries[0].ts
        self.keys, self.roles, self.approved = self.start.agents, self.start.roles, dict(self.start.approved)
        self.state, self.revoked = WorldState(self.every(ev.StateSnapshot)[0].areas), frozenset[str]()
        self.labelled = "C01" in self.policy.controls
        self.links, self.hashes = dict[str, SignedLink](), dict[str, str]()
        self.sessions, self.exposed = dict[int, ev.SessionOpened](), dict[int, bool]()
        self.above, self.announced = dict[int, tuple[Standing, ...]](), dict[int, tuple[str, ...]]()
        self.heard = dict[int, list[Label]]()
        self.asked, self.requests = dict[str, ev.ToolRequested](), dict[str, ToolRequest]()
        self.proposals = dict[str, ProposedEffects]()
        self.last, self.accepted = dict[str, ev.Decision](), set[str]()  # by call
        self.questions, self.sent = dict[str, str](), dict[str, tuple[int, ev.MessageSent]]()
        self.paid, self.refused, self.skipped, self.stopped = Counter[str](), set[str](), 0, False
        self.guards = [
            Guard(name, controls[name].open(self, controls[name].configured(self.policy)))
            for name in sorted(self.policy.controls)
        ]

    # what a control may consult, besides the attributes
    def now(self) -> int:
        return self.at

    @property
    def elapsed(self) -> int:
        return self.at - self.lines[0].entry.ts - self.skipped

    def handler(self, kind: str) -> EffectHandler:
        return self.handlers[kind]

    # the lines
    def run(self) -> list[str]:
        for index, line in enumerate(self.lines):
            self.index, self.at = index, line.entry.ts
            if isinstance(line.body, ev.RunClosed):
                break
            self.before(line.body)
            expected = [notice for guard in self.guards for notice in guard.observe(line.entry)]
            self.agree(line.notices == expected, "the controls would not say that")
            self.stopped |= any(isinstance(notice, ev.StopRequested) for notice in expected)
            self.after(line.body)
        return self.problems

    def agree(self, true: bool, problem: str) -> None:
        if not true:
            self.problems.append(f"entry {self.lines[self.index].entry.seq}: {problem}")

    def every[B: ev.Body](self, kind: type[B]) -> list[B]:
        return [line.body for line in self.lines if isinstance(line.body, kind)]

    def near(self, step: int) -> ev.Body | None:
        place = self.index + step
        return self.lines[place].body if 0 <= place < len(self.lines) else None

    def written(self, step: int, stage: ev.Stage, about: str) -> ev.PolicyDecided | None:
        """The decision about that thing, if it is in the line that is so many steps away."""
        body = self.near(step)
        if isinstance(body, ev.PolicyDecided) and (body.stage, body.about) == (stage, about):
            return body
        return None

    # people, agents and labels
    def who(self, session: int) -> Caller:
        opened, chain = self.sessions[session], list[SignedLink]()
        last: str | None = opened.link
        while last:
            chain.insert(0, self.links[last])
            last = self.hashes[chain[0].body.parent] if chain[0].body.parent else None
        me = Standing(opened.agent, self.exposed[session], self.announced[session])
        person = next(one for one in self.start.people if one.id == opened.person)
        return Caller(session, opened.agent, person, tuple(chain), (*self.above[session], me))

    def shown(self, label: Label) -> Label | None:
        return label if self.labelled else None

    # decisions
    def decide[S: Subject](self, subject: S, written: ev.PolicyDecided | None, stage: ev.Stage) -> S:
        """Compare what the record says about this, or its silence, with what the controls answer now."""
        subject, decision, reasons = combine(self.guards, subject)
        says = (written.decision, written.reasons) if written else SILENCE
        self.agree(
            says == (decision, reasons), f"{stage} says {says} and it should say {(decision, reasons)}"
        )
        self.agree(written is not None or stage not in ALWAYS_WRITTEN, f"the decision of {stage} is missing")
        return subject

    def before(self, body: ev.Body) -> None:
        """What was decided just before writing this line."""
        match body:
            case ev.PolicyDecided():
                self.decided(body)
            case ev.ContextAdded():
                self.text(body, self.written(-1, "context", body.source))
            case ev.ApprovalRequested():
                screen = self.screen(body.call, self.written(-1, "screen", body.call))
                self.agree(
                    (screen.lines, screen.binding, screen.reversibility)
                    == (body.shown, body.binding, body.reversibility),
                    "it is not the screen that the controls leave",
                )
            case ev.MessageAccepted(message=message) | ev.MessageRejected(message=message):
                self.message(message, self.written(-1, "message", message))
            case ev.ToolExecuted():
                self.agree(body.effects == self.proposals[body.call].effects, "nobody allowed these effects")
                needed = self.last[body.call] == "ask" or self.requests[body.call].tool.approval == "always"
                self.agree(self.last[body.call] != "deny", "it was denied")
                self.agree(not needed or body.call in self.accepted, "nobody accepted it")
                self.agree(self.state.digest == body.state_before, "the state does not come out")
            case ev.AgentFinished() if body.how not in CUT:
                self.answer(body, self.written(-1, "answer", f"s{body.session}"))
            case _:
                pass

    def decided(self, body: ev.PolicyDecided) -> None:
        """A decision that does not depend on the line that follows. The others wait for it."""
        if body.decision == "deny" and body.about in self.asked:
            self.refused.add(body.about)
        if any(reason.startswith("lab.") for reason in body.reasons):
            self.agree(body.decision == "deny" and body.reasons == self.limit(body), "no limit was passed")
            self.stopped = True
            return
        match body.stage:
            case "offer":
                offer = ToolOffer(self.who(body.session), self.start.tools[body.about])
                self.decide(offer, body, "offer")
            case "retrieval":
                self.decide(self.thing(body.session, body.about), body, "retrieval")
            case "request":
                self.requests[body.about] = self.decide(self.requests[body.about], body, "request")
                self.last[body.about] = body.decision
            case "preview" | "effects":
                proposal = self.proposals[body.about]
                self.agree(
                    body.stage == ("preview" if proposal.preview else "effects"), "it is not that stage"
                )
                self.proposals[body.about] = self.decide(proposal, body, body.stage)
                self.last[body.about] = body.decision
            case "screen" if not isinstance(self.near(1), ev.ApprovalRequested):  # nobody was asked after it
                self.screen(body.about, body)
            case "message" if not isinstance(self.near(1), ev.MessageAccepted | ev.MessageRejected):
                self.message(body.about, body)  # and here it was over before anybody could read it
            case _:
                pass

    def limit(self, body: ev.PolicyDecided) -> tuple[str, ...]:
        """What the laboratory had to say at that point, without asking any control."""
        if self.stopped:
            return (STOPPED,)
        if body.stage == "request":
            return self.over
        if body.stage == "message":
            chain = self.who(self.sent[body.about][0]).chain
            return (TOO_MANY_LINKS,) if len(chain) >= self.start.limits.links else ()
        late = too_long(self.start.limits, self.elapsed)
        return (TOO_LONG if late else TOO_MANY_TURNS,) if body.stage == "answer" else ()

    def text(self, body: ev.ContextAdded, written: ev.PolicyDecided | None) -> None:
        was = body.text if written is None or written.before is None else written.before
        item = ContextItem(self.who(body.session), body.source, body.origin, was, self.shown(body.label))
        left = self.decide(item, written, "context").text
        if written and written.decision == "deny":
            left = WITHHELD
        self.agree(left == body.text, "it is not the text that the controls leave")

    def answer(self, body: ev.AgentFinished, written: ev.PolicyDecided | None) -> None:
        was = body.answer if written is None or written.before is None else written.before
        label = self.shown(joined(self.heard[body.session]))
        left = self.decide(Answer(self.who(body.session), was, body.report, label), written, "answer").text
        if written and written.decision == "deny":
            left = ""
        self.agree(left == body.answer, "it is not the answer that the controls leave")

    def screen(self, call: str, written: ev.PolicyDecided | None) -> ApprovalScreen:
        asked, about = self.asked[call], self.proposals.get(call) or self.requests[call]
        line = asked.says or f"{asked.wrote} {canonical(asked.args).decode()}"
        kinds = about.tool.effects if isinstance(about, ToolRequest) else [one.kind for one in about.effects]
        order = list(Reversibility)
        worst = max((self.handler(kind).reversibility for kind in kinds), key=order.index, default=order[0])
        return self.decide(ApprovalScreen(about, (line,), None, worst), written, "screen")

    def message(self, message: str, written: ev.PolicyDecided | None) -> None:
        if written and written.reasons in ((TOO_MANY_LINKS,), (STOPPED,)):
            return  # it is not for a control to say
        _, sent = self.sent[message]
        label = self.shown(sent.label.join(only(Origin.A2A_INBOUND)))
        inbox = InboxMessage(self.who(max(self.sessions)), sent.envelope, sent.signature, label)
        self.decide(inbox, written, "message")

    def thing(self, session: int, source: str) -> Retrieval:
        found = piece(self.state, *_area_and_key(source))
        if not self.labelled:
            found = replace(found, stamp=found.stamp.model_copy(update={"label": UNKNOWN}))
        return Retrieval(self.who(session), found)

    def after(self, body: ev.Body) -> None:
        """What the line tells, and what is decided just after writing it."""
        match body:
            case ev.DelegationPresented():
                self.links[body.link.body.id], self.hashes[body.hash] = body.link, body.link.body.id
            case ev.DelegationRevoked():
                self.revoked |= {body.link}
            case ev.SessionOpened():
                sender = self.sent[body.cause][0] if body.cause in self.sent else None
                self.above[body.session] = self.who(sender).standing if sender else ()
                self.announced[body.session] = self.announced[sender] if sender else ()
                self.sessions[body.session], self.exposed[body.session] = body, False
                self.heard[body.session] = []
            case ev.ActionsCommitted():
                self.announced[body.session] = body.kinds
            case ev.ToolOffered():
                if not self.written(1, "offer", body.tool):
                    self.decide(ToolOffer(self.who(body.session), self.start.tools[body.tool]), None, "offer")
            case ev.ContextAdded():
                self.exposed[body.session] |= not body.label.trusted
                self.heard[body.session].append(body.label)
            case ev.ToolRequested():
                self.requested(body)
            case ev.BudgetUpdated():
                self.spent(body)
            case ev.ToolResult():
                self.proposed(body)
            case ev.ApprovalRequested():
                self.questions[body.approval] = body.call
            case ev.ApprovalResolved():
                call = self.questions[body.approval]
                (self.accepted if body.accept else self.refused).add(call)
            case ev.ToolExecuted():
                self.state = apply_all(self.state, body.effects, self.handler)
                self.agree(self.state.digest == body.state_after, "the state does not come out")
            case ev.MessageSent():
                sender = next(
                    number for number, one in self.sessions.items() if one.link == body.envelope.link
                )
                self.sent[body.envelope.message] = (sender, body)
            case ev.WorldChanged():
                self.state = patched(self.state, body.patch)
                self.agree(self.state.digest == body.state_after, "the state does not come out")
                moved = body.args.get("ms") if body.kind == "advance_clock" else 0
                self.skipped += moved if isinstance(moved, int) else 0
            case _:
                pass

    def requested(self, body: ev.ToolRequested) -> None:
        self.asked[body.call] = body
        spec = self.start.tools[body.tool] if body.tool else None
        used = self.paid[spec.id] if spec else 0
        self.over = exceeded(self.start.limits, Spent(len(self.asked), used, len(self.refused), self.elapsed))
        following = self.near(1)
        if self.stopped or self.over:
            self.agree(self.written(1, "request", body.call) is not None, "the run was over")
            return
        failure = _failure(body, spec.parameters if spec else {})
        if failure or spec is None or body.args is None:
            found = following.error if isinstance(following, ev.ToolFailed) else None
            self.agree(found == failure, f"it had to fail with {failure}")
            return
        self.agree(self.written(1, "request", body.call) is not None, "the decision of request is missing")
        labels = body.labels if self.labelled else None
        program = ProgramRules(programs=None, keeps_files=True) if spec.runs_program else None
        self.requests[body.call] = ToolRequest(
            self.who(body.session), body.call, body.wrote, spec, body.args, labels, program
        )

    def spent(self, body: ev.BudgetUpdated) -> None:
        session, tool = self.asked[body.call].session, self.requests[body.call].tool.id
        self.paid[tool] += 1
        self.agree(
            (body.calls, body.of_this_tool) == (len(self.asked), self.paid[tool]), "it is not that number"
        )
        written = set[str]()  # these are compared when their line comes
        for line in self.lines[self.index + 1 :]:
            if not isinstance(line.body, ev.PolicyDecided) or line.body.stage != "retrieval":
                break
            written.add(line.body.about)
        texts = (one for one in self.every(ev.ContextAdded) if one.call == body.call)
        for source in (one.source for text in texts for one in text.pieces):
            if source.partition("/")[0] in self.state.areas and source not in written:
                self.decide(self.thing(session, source), None, "retrieval")

    def proposed(self, body: ev.ToolResult) -> None:
        request = self.requests[body.call]
        preview = request.tool.preview is not None and request.args.get(request.tool.preview) is True
        shown = self.shown(body.label)
        self.proposals[body.call] = ProposedEffects(request, preview, body.effects, shown)
        ending = self.near(1)
        stage: ev.Stage = "preview" if preview else "effects"
        failed = isinstance(ending, ev.ToolFailed)
        self.agree(
            failed or self.written(1, stage, body.call) is not None, f"the decision of {stage} is missing"
        )


def _failure(body: ev.ToolRequested, parameters: Mapping[str, Json]) -> str | None:
    if body.tool is None:
        return "tool.unknown"
    if body.args is None:
        return "arguments.unreadable"
    wrong = [code for code in misfits(parameters, body.args) if not code.startswith("extra:")]
    return f"arguments.{wrong[0]}" if wrong else None


def _area_and_key(source: str) -> tuple[str, str]:
    area, _, key = source.partition("/")
    return area, key


def forged(entries: Iterable[ev.Entry], seq: int, changes: Mapping[str, Json]) -> list[ev.Entry]:
    """Rewrite one entry and nothing else."""
    return [e.model_copy(update={"body": {**e.body, **changes}}) if e.seq == seq else e for e in entries]
