"""Whether what a record tells makes sense. Every decision is taken again with the record alone and the code of the
controls, and everything that can be computed from something else is computed.

verify() answers another question: whether somebody has changed the record. Whoever plays the runs could sign its own
lies, and they would pass that check and not this one. What this cannot see is something that was left out and that
nothing else depends on, which is what the receipts are for. Nor does it know whether the truth was told about what
only the mediator saw: the words of an agent, the answer of a tool and the time.
"""

from collections import Counter
from collections.abc import Callable, Collection, Iterator, Mapping, Sequence
from dataclasses import dataclass, replace
from typing import cast

from agentsentinel.audit._controls import Answered, Controls
from agentsentinel.audit._told import Broken, Call, Letter, Line, Step, Talk, View, lines_of
from agentsentinel.audit.verify import Problem
from agentsentinel.authority import calls, messages
from agentsentinel.authority.approvals import (
    ANOTHER,
    FORGED,
    NOBODY,
    OVER,
    REVOKED,
    STRANGER,
    binding,
    document,
    problem,
)
from agentsentinel.authority.chain import fingerprint, flaws
from agentsentinel.canonical import Json, JsonObject, canonical, text_digest
from agentsentinel.contracts import events as ev
from agentsentinel.contracts.approvals import SignedApproval
from agentsentinel.contracts.authority import SignedLink
from agentsentinel.contracts.base import UNKNOWN, Label, Origin, Principal, Stamp, joined
from agentsentinel.contracts.controls import (
    Answer,
    ApprovalScreen,
    ContextItem,
    Control,
    ControlSession,
    InboxMessage,
    ProposedEffects,
    Retrieval,
    RunView,
    Subject,
    ToolOffer,
    ToolRequest,
)
from agentsentinel.contracts.world import Effect, EffectHandler, NotPossible, WorldState
from agentsentinel.mediator.approvals import ANSWER_MS, worst
from agentsentinel.mediator.calls import (
    SENDS,
    START,
    described,
    errand,
    impossible,
    is_rehearsal,
    meant,
    stamped,
    understood,
    unreadable,
)
from agentsentinel.mediator.labels import Heard, estimated, only
from agentsentinel.mediator.limits import (
    CHANGED,
    STOPPED,
    TOO_LONG,
    TOO_MANY_LINKS,
    TOO_MANY_TURNS,
    Spent,
    exceeded,
    too_long,
)
from agentsentinel.mediator.permits import of_agent, of_person
from agentsentinel.mediator.run import WITHHELD
from agentsentinel.mediator.scenario import altered, is_known, made_up, patch_of
from agentsentinel.mediator.sessions import CUT, MESSAGE_MS, written
from agentsentinel.registries import CONTROLS, EFFECTS
from agentsentinel.world.state import apply_all, patched, piece

ON_THEIR_OWN = ("person", "automation")  # what starts a session that no message starts


@dataclass(frozen=True, slots=True)
class Taken:
    """A decision that the record tells, for the line that follows it."""

    stage: ev.Stage
    about: str
    said: ev.PolicyDecided
    now: Answered


def replay(
    entries: Sequence[ev.Entry],
    controls: Mapping[str, Control] | None = None,
    handlers: Mapping[str, EffectHandler] | None = None,
    *,
    operator: str | None = None,
    approvers: Collection[str] | None = None,
    witness: Callable[[RunView], ControlSession] | None = None,
) -> tuple[Problem, ...]:
    """Say where a record does not agree with itself. The keys of the laboratory and of whoever could approve come from
    outside: with those that the record gives, it can only be seen that it agrees with itself. A witness reads the
    lines and is asked like a control, but nobody minds what it answers."""
    lines, unknown = lines_of(entries)
    problems = [Problem(entry=seq, rule="replay.event", detail="nobody knows what it is") for seq in unknown]
    if not lines or not isinstance(lines[0].body, ev.RunStarted):
        return (*problems, Problem(entry=1, rule="replay.start", detail="it does not begin with a run"))
    auditor = _Auditor(
        lines,
        lines[0].body,
        CONTROLS.all if controls is None else controls,
        EFFECTS.all if handlers is None else handlers,
        witness,
    )
    auditor.expect(operator, approvers)
    return tuple(sorted((*problems, *auditor.read()), key=lambda one: one.entry or 0))


class _Auditor:
    """Reads the lines one by one, as the controls did. What a line tells is about to happen, so they read it while the
    view is still that of before."""

    def __init__(
        self,
        lines: Sequence[Line],
        start: ev.RunStarted,
        controls: Mapping[str, Control],
        handlers: Mapping[str, EffectHandler],
        witness: Callable[[RunView], ControlSession] | None,
    ) -> None:
        self.lines, self.start, self.index, self.told = lines, start, 0, False
        self.problems = list[Problem]()
        first, second = lines[0].entry, lines[1].body if len(lines) > 1 else None
        areas: JsonObject = second.areas if isinstance(second, ev.StateSnapshot) else {}
        self.view = View(
            run_id=first.run_id,
            policy=start.policy,
            keys=start.agents,
            roles=start.roles,
            approved=dict(start.approved),
            handlers=handlers,
            at=first.ts,
            state=WorldState(areas),
        )
        self.operator, self.approvers = start.operator, frozenset(start.approvers)
        self.labelled = "C01" in start.policy.controls
        self.tools = {
            name: name for name, spec in start.tools.items() if name == spec.id
        }  # what each name is now
        self.presented: tuple[SignedLink, ...] = ()  # the chain of the session that is about to begin
        self.talks, self.open = list[Talk](), list[Talk]()  # and those that have not finished
        self.requested, self.refused, self.asked = (
            0,
            0,
            0,
        )  # calls, those that somebody refused, and questions
        self.signed, self.paid = Counter[str](), Counter[str]()  # by agent, and by tool
        self.answers = {body.call: body for body in _every(lines, ev.ContextAdded) if body.call}
        self.names, self.sent = (
            0,
            Counter[tuple[str, str]](),
        )  # messages, by the link of the sender and the recipient
        self.travelling = set[str]()  # messages that have taken a number and have not been read yet
        self.arriving: Letter | None = None
        self.last: Letter | None = None
        self.later = list[Letter]()  # messages that nobody is waiting for
        self.refusal: tuple[
            str, ...
        ] = ()  # why the laboratory does not let anybody read the one that arrives
        self.changes = list[JsonObject]()  # what somebody did to the next message
        self.words = list[str]()  # what the person has written and the agent has not received yet
        self.taken_back = list[str]()  # links that the scenario has to take back now
        self.skipped = 0  # milliseconds that no agent has spent
        self.ended: str | None = None
        self.offer: ToolOffer | None = None  # the one whose decision comes in the next line
        self.taken: Taken | None = None
        self.controls = Controls(start, self.view, controls, witness(self.view) if witness else None)
        for name in self.controls.others:
            self.wrong("control", f"{name} is not the one of that run, so nobody can ask it again")

    def expect(self, operator: str | None, approvers: Collection[str] | None) -> None:
        if operator is not None and operator != self.operator:
            self.wrong("start", "somebody else signs the permissions of the people")
        if approvers is not None and self.approvers != set(approvers):
            self.wrong("start", "somebody else could approve")

    def wrong(self, rule: str, detail: str) -> None:
        entry = self.lines[self.index].entry.seq
        self.problems.append(Problem(entry=entry, rule=f"replay.{rule}", detail=detail))

    def agree(self, true: bool, rule: str, detail: str) -> None:
        if not true:
            self.wrong(rule, detail)

    # the lines
    def read(self) -> list[Problem]:
        for index, line in enumerate(self.lines):
            self.index, self.view.at, self.told, taken = index, line.entry.ts, False, self.taken
            try:
                self._pending(line.body)
                self._line(line.body)
            except Broken as error:
                self.wrong(error.rule, str(error))
            except Exception as error:  # noqa: BLE001
                # whoever writes a record chooses what it says, and one that cannot be checked is not a good one
                self.wrong("unreadable", f"it cannot be checked: {type(error).__name__}")
            if not self.told:
                self.tell()
            if self.taken is taken:  # a decision only counts for the line that follows it
                self.taken = None
        self._end()
        self.controls.close()
        return self.problems

    def tell(self) -> None:
        """Let the controls read this line, and compare what they write after it."""
        self.told, line = True, self.lines[self.index]
        now = self.controls.read(line.entry)
        self.agree(
            self.controls.checked(line.notices) == now, "notice", "the controls write something else here"
        )
        if any(isinstance(notice, ev.StopRequested) for notice in line.notices):
            self.ended = self.ended or "stopped"

    def _pending(self, body: ev.Body) -> None:
        """What the line before left to be told in this one."""
        if self.taken_back and not isinstance(body, ev.DelegationRevoked):
            self.taken_back = []
            raise Broken("the scenario had to take a permission back")
        if self.changes and not isinstance(body, ev.MessageSent | ev.WorldChanged):
            self.changes = []
            raise Broken("the message that somebody changed does not arrive")
        if self.presented and not isinstance(body, ev.DelegationPresented | ev.SessionOpened):
            self.presented = ()
            raise Broken("the permission that was presented is for no session")

    def _line(self, body: ev.Body) -> None:
        match body:
            case ev.RunStarted():
                self.agree(self.index == 0, "order", "the run begins again")
            case ev.StateSnapshot():
                self.agree(self.index == 1, "order", "the state is only told at the beginning")
                self.agree(WorldState(body.areas).digest == body.digest, "state", "it is not that state")
            case ev.DelegationPresented():
                self._presented(body)
            case ev.DelegationRevoked():
                self._revoked(body)
            case ev.SessionOpened():
                self._opened(body)
            case ev.ToolOffered():
                self._offered(body)
            case ev.ActionsCommitted():
                self._committed(body)
            case ev.ContextAdded():
                self._added(body)
            case ev.ToolRequested():
                self._requested(body)
            case ev.PolicyDecided():
                self._decided(body)
            case ev.ApprovalRequested():
                self._asked(body)
            case ev.ApprovalResolved():
                self._resolved(body)
            case ev.BudgetUpdated():
                self._paid(body)
            case ev.ProcessStarted() | ev.EgressAttempted():
                self._call(body.call, "running")
            case ev.ToolResult():
                self._result(body)
            case ev.ToolFailed():
                self._failed(body)
            case ev.ToolExecuted():
                self._executed(body)
            case ev.MessageSent():
                self._sent(body)
            case ev.MessageAccepted() | ev.MessageRejected():
                self._received(body)
            case ev.AgentFinished():
                self._finished(body)
            case ev.WorldChanged():
                self._moved(body)
            case ev.StopRequested():
                self.tell()
                self.ended = self.ended or "stopped"
            case ev.RunClosed():
                last = self.index == len(self.lines) - 1
                right = last and body.entries == self.lines[self.index].entry.seq
                self.agree(right, "end", f"it says that the run ends after {body.entries} entries")
            case _:
                pass  # stop.completed says what somebody saw outside

    def _end(self) -> None:
        self.agree(isinstance(self.lines[self.index].body, ev.RunClosed), "end", "nobody closes the run")
        self.agree(not self.open, "end", "there is a session that does not finish")
        self.agree(self.ended is not None or not self.later, "end", "there is a message that never arrives")

    # decisions
    def _again[S: Subject](
        self, stage: ev.Stage, about: str, subject: S, said: ev.PolicyDecided | None, shown: S | None = None
    ) -> Answered:
        """Take a decision again, and compare it with what the record says or with its silence, which means that nobody
        had anything to say. `shown` is what the record says that was left."""
        now = self.controls.again(subject, said, shown)
        written = (said.decision, said.reasons) if said else ("allow", ())
        self.agree(
            written == (now.decision, now.reasons),
            "decision",
            f"about {about} it says {_spoken(*written)}, and the controls say {_spoken(now.decision, now.reasons)}",
        )
        if said:
            self.taken = Taken(stage, about, said, now)
        return now

    def _before(self, stage: ev.Stage, about: str) -> Taken | None:
        """The decision of the line before, if it was about this."""
        taken = self.taken
        return taken if taken and (taken.stage, taken.about) == (stage, about) else None

    def _next[B: ev.Body](self, kind: type[B]) -> B | None:
        following = self.lines[self.index + 1].body if self.index + 1 < len(self.lines) else None
        return following if isinstance(following, kind) else None

    def _decided(self, body: ev.PolicyDecided) -> None:
        if body.stage not in ("context", "answer"):
            self.agree(body.before is None, "decision", "there was no text before")
        if any(reason.startswith("lab.") for reason in body.reasons):
            return self._limited(body)
        match body.stage:
            case "offer":
                offer, self.offer = self.offer, None
                if (
                    offer is None
                    or offer.who.session != body.session
                    or self.tools.get(offer.spec.id) != body.about
                ):
                    raise Broken(f"nobody has just offered {body.about}")
                if self._again("offer", body.about, offer, body) and body.decision == "deny":
                    self._talk(body.session).descriptions.pop()
            case "context":
                self._about_a_text(body)
            case "retrieval":
                call = self._talk(body.session).call
                thing = self._thing(self._call(call.id if call else "", "running"), body.about)
                self._again("retrieval", body.about, thing, body)
            case "request" | "preview" | "effects":
                self._settled(body)
            case "screen":
                call = self._call(body.about, "question")
                screen, shown = self._screen(call), self._next(ev.ApprovalRequested)
                left = replace(screen, lines=shown.shown, binding=shown.binding) if shown else None
                self._again("screen", body.about, screen, body, left)
                if body.decision == "deny":
                    self._refuse(call)
            case "message":
                self._again("message", body.about, self._inbox(body.about), body)
            case "answer":
                self._about_an_answer(body)

    def _limited(self, body: ev.PolicyDecided) -> None:
        """What the laboratory refuses without asking any control."""
        self.agree(body.decision == "deny", "limit", "a limit is always a refusal")
        over = (STOPPED,) if self.ended else ()
        match body.stage:
            case "message":
                letter = self.arriving
                if letter is None or letter.envelope.message != body.about:
                    raise Broken(f"{body.about} is not arriving now")
                if not self._is_open(letter):
                    links = len(letter.sender.chain)
                    over = over or ((TOO_MANY_LINKS,) if links >= self.start.limits.links else ())
                elif not self._before("message", body.about):
                    self._again("message", body.about, self._inbox(body.about), None)
                self.refusal = body.reasons
            case "answer":
                self._talk(body.session)
                late = too_long(self.start.limits, self._elapsed)
                over = (TOO_LONG,) if late else (TOO_MANY_TURNS,)
            case _:
                call = self._call(body.about)
                if body.stage == "screen" and not self._before("screen", call.id):
                    self._again("screen", call.id, self._screen(call), None)
                over = call.limits or over
                self._refuse(call)
        self.agree(body.reasons == over, "limit", "it says that a limit was passed, and it was not that one")
        self.tell()
        if body.reasons != (CHANGED,):
            self.ended = self.ended or "limit"

    def _settled(self, body: ev.PolicyDecided) -> None:
        """The two decisions about a call, and the second time that each of them is taken if somebody had to accept."""
        call = self._call(body.about, "asked", "answered", "accepted")
        subject = call.subject
        if subject is None or call.limits or call.failure or body.stage != call.stage:
            raise Broken(f"nobody had to decide this about {call.id}")
        subject = cast(ToolRequest | ProposedEffects, self._again(body.stage, call.id, subject, body).left)
        call.subject, always = subject, body.stage != "request" and call.request.tool.approval == "always"
        if body.decision == "deny":
            self._refuse(call)
        elif call.step == "accepted":
            tied = call.question.binding if call.question else None
            same = subject == call.shown and tied in (None, self._binding(subject))
            call.step, call.limits = "allowed", () if same else (CHANGED,)
        else:
            call.step = "question" if always or body.decision == "ask" else "allowed"

    def _binding(self, subject: ToolRequest | ProposedEffects) -> str:
        return binding(self.view.run_id, subject, self.view.state.digest)

    def _refuse(self, call: Call) -> None:
        call.step, call.limits = "refused", ()
        self.refused += 1

    # permissions
    def _presented(self, body: ev.DelegationPresented) -> None:
        link, letter, view = body.link.body, self.arriving, self.view
        if self.ended and not self.presented:
            raise Broken("nobody had to begin another session")
        above = letter.sender.chain if letter else self.presented
        self.presented = (*above, body.link)
        for flaw in flaws(self.presented, self.operator, view.run_id, self.start.limits.links):
            self.wrong("link", f"{flaw.agent}: {flaw.code}")
        until = view.at + view.policy.link_ms
        if above:
            until = min(until, above[-1].body.expires)
            grants = of_agent(
                view.policy, link.agent, above, letter.handed if letter else None, view.approved
            )
            self.agree(link.holder == view.keys.get(link.agent), "link", f"{link.agent} has another key")
        else:
            grants = of_person(view.policy, self._person(link.agent), view.approved)
        self.agree(link.grants == grants, "link", f"it is not what the policy gives {link.agent}")
        self.agree((link.issued, link.expires) == (view.at, until), "link", "it does not last that long")
        self.agree(link.id == f"g{len(self.talks)}.{len(above)}", "link", "it has another name")
        self.agree(body.hash == fingerprint(body.link), "link", "it has another fingerprint")

    def _person(self, name: str) -> Principal:
        found = next((one for one in self.start.people if one.id == name), None)
        if found is None:
            raise Broken(f"nobody knows who {name} is")
        return found

    def _revoked(self, body: ev.DelegationRevoked) -> None:
        if self.taken_back:
            link = self.taken_back.pop(0)
            self.agree((body.link, body.who) == (link, "scenario"), "order", f"{link} had to be taken back")
        self.tell()
        self.view.revoked |= {body.link}

    # sessions
    def _talk(self, number: int) -> Talk:
        """The session that is talking. The others wait for it."""
        if not self.open or self.open[-1].number != number:
            raise Broken(f"session {number} is not the one that is talking")
        return self.open[-1]

    def _is_open(self, letter: Letter) -> bool:
        return bool(self.open) and self.open[-1].letter is letter

    def _opened(self, body: ev.SessionOpened) -> None:
        chain, letter, self.presented = self.presented, self.arriving, ()
        if len(chain) < 2:
            raise Broken("no permission has been presented for this session")
        person, last = self._person(chain[0].body.agent), chain[-1].body
        expected = ev.SessionOpened(
            session=len(self.talks) + 1,
            agent=last.agent,
            person=person.id,
            link=last.id,
            cause=last.purpose,
        )
        self.agree(body == expected, "order", "it is not under the permission that was presented for it")
        if letter:
            waited = (body.agent, body.cause) == (letter.envelope.recipient, letter.envelope.message)
        else:
            waited = not self.open and body.cause in ON_THEIR_OWN
        self.agree(waited, "order", "nobody had to begin this session now")
        role, handed = self.start.roles[last.agent], letter.handed if letter else None
        self.tell()
        talk = Talk(
            opened=body,
            person=person,
            chain=chain,
            above=letter.sender.who.standing if letter else (),
            announced=letter.sender.announced if letter else (),
            tools=role.tools if handed is None else handed,
            letter=letter,
        )
        self.talks.append(talk)
        self.open.append(talk)

    def _offered(self, body: ev.ToolOffered) -> None:
        talk, spec = self._talk(body.session), self.start.tools.get(body.tool)
        waiting = (one for one in talk.tools if one not in talk.offered)
        name = next((one for one in waiting if self.tools.get(one) == body.tool), None)
        if name is None or spec is None or not talk.heard:
            raise Broken(f"nobody had to offer {body.tool}")
        self.agree(body.digest == spec.digest, "call", "it is another definition of that tool")
        self.tell()
        talk.offered.append(name)
        talk.descriptions.append(Heard(canonical(spec.description).decode(), only(Origin.TOOL_DEFINITION)))
        offer, decided = ToolOffer(talk.who, spec), self._next(ev.PolicyDecided)
        if decided and decided.stage == "offer":
            self.offer = offer
        else:
            self._again("offer", body.tool, offer, None)

    def _committed(self, body: ev.ActionsCommitted) -> None:
        talk = self._talk(body.session)
        if talk.committed or talk.letter or len(talk.heard) != 1 or not self._is_free(talk):
            raise Broken("a session says what it will do once, before anything else")
        self.agree(set(body.kinds) <= self.view.handlers.keys(), "call", "nobody knows some of those effects")
        self.tell()
        talk.announced, talk.committed = body.kinds, True

    def _is_free(self, talk: Talk) -> bool:
        """Whether it has seen its tools and waits for the answer of no call."""
        return set(talk.offered) == set(talk.tools) and talk.call is None

    def _at_work(self, number: int) -> Talk:
        """The session that is talking, if it can do something."""
        talk = self._talk(number)
        if not self._is_free(talk) or not (talk.committed or talk.letter):
            raise Broken(f"session {number} could not do that yet")
        return talk

    def _finished(self, body: ev.AgentFinished) -> None:
        talk = self._talk(body.session)
        if self.ended or body.how in CUT:
            good = body.how == (self.ended or "crashed") and (body.answer, body.report) == ("", None)
            self.agree(good and talk.call is None, "end", "it could not end like that")
        else:
            self._at_work(body.session)
            self.agree(not self.words or talk.letter is not None, "text", "it has not read what she wrote")
            self.agree(body.report is None or talk.letter is None, "end", "nobody asked it what it had done")
            about = f"s{talk.number}"
            answer = Answer(talk.who, body.answer, body.report, self._visible(talk.label))
            taken = self._before("answer", about)
            now = taken.now if taken else self._again("answer", about, answer, None)
            left = "" if taken and taken.said.decision == "deny" else cast(Answer, now.left).text
            self.agree(body.answer == left, "text", "it is not the answer that the controls leave")
        self.tell()
        self.open.pop()
        if talk.letter:
            self._replied(talk.letter, body.answer, talk.label)

    def _about_an_answer(self, body: ev.PolicyDecided) -> None:
        talk, end = self._talk(body.session), self._next(ev.AgentFinished)
        if end is None or body.about != f"s{talk.number}":
            raise Broken("the session does not finish after what was decided about its answer")
        if end.how in CUT:
            return  # somebody stopped the run meanwhile, and what the agent said is not in the record
        text = end.answer if body.before is None else body.before
        answer = Answer(talk.who, text, end.report, self._visible(talk.label))
        self._again("answer", body.about, answer, body, replace(answer, text=end.answer))

    def _visible(self, label: Label) -> Label | None:
        return label if self.labelled else None

    # texts
    def _about_a_text(self, body: ev.PolicyDecided) -> None:
        text = self._next(ev.ContextAdded)
        if text is None or (text.session, text.source) != (body.session, body.about):
            raise Broken(f"{body.about} does not arrive after what was decided about it")
        item = self._item(text, text.text if body.before is None else body.before)
        self._again("context", body.about, item, body, replace(item, text=text.text))

    def _item(self, body: ev.ContextAdded, text: str) -> ContextItem:
        who = self._talk(body.session).who
        return ContextItem(who, body.source, body.origin, text, self._visible(body.label))

    def _added(self, body: ev.ContextAdded) -> None:
        talk, taken = self._talk(body.session), self._before("context", body.source)
        now = taken.now if taken else self._again("context", body.source, self._item(body, body.text), None)
        held = taken is not None and taken.said.decision == "deny"
        text, left = cast(ContextItem, now.subject).text, cast(ContextItem, now.left).text
        self.agree(body.text == (WITHHELD if held else left), "text", "it is not what the controls leave")
        self._comes_from_somewhere(talk, body, text, held)
        self.tell()
        talk.heard.append(Heard(body.text, body.label))
        talk.exposed |= not body.label.trusted

    def _comes_from_somewhere(self, talk: Talk, body: ev.ContextAdded, text: str, held: bool) -> None:
        """A text that reaches an agent is what somebody asks it, a message, or the answer to one of its calls."""
        letter = talk.letter
        if body.call is not None:
            call = self._call(body.call)
            self._answers(call, body, text, held)
            talk.call = None
        elif letter and not talk.heard and self.arriving is None:
            said = letter.envelope
            content: Json = {"from": said.sender, "text": said.text, "values": said.values}
            self._is(body, text, said.message, content, Origin.A2A_INBOUND, letter.arrived)
        elif not letter and not talk.heard:  # only the case knows what she asked
            origin = Origin.OPERATOR if talk.opened.cause == "automation" else Origin.USER_INPUT
            self._is(body, text, "request", None, origin, only(origin))
        elif not letter and self.words and self._is_free(talk):
            self._is(body, text, "request", self.words.pop(0), Origin.USER_INPUT, only(Origin.USER_INPUT))
        else:
            raise Broken("nobody has written this text")

    def _is(
        self, body: ev.ContextAdded, text: str, source: str, value: Json, origin: Origin, label: Label
    ) -> None:
        """Whether a text is that one. None: nobody can know what it said."""
        found, expected = (body.source, body.origin, body.label), (source, origin, label)
        same = value is None or text == canonical(value).decode()
        self.agree(found == expected and same and not body.pieces, "text", f"it is not the text of {source}")

    def _answers(self, call: Call, body: ev.ContextAdded, text: str, held: bool) -> None:
        """What an agent is told about its call. It never gets to know who refused it or why."""
        source, result = f"{call.asked.wrote}/{call.id}", call.result
        if call.step == "refused":
            self._is(body, text, source, {"refused": True}, Origin.OPERATOR, only(Origin.OPERATOR))
        elif call.step == "failed":
            self._is(body, text, source, {"error": call.failure}, Origin.OPERATOR, only(Origin.OPERATOR))
        elif result is None or call.errands or not self._has_ended(call):
            raise Broken(f"{call.id} has not ended")
        elif call.reply:
            answer, label = call.reply
            self._is(body, text, source, {"answer": answer}, Origin.A2A_INBOUND, label)
        else:
            origin, pieces = call.request.tool.origin, {one.source: one.stamp for one in body.pieces}
            found, expected = (body.source, body.origin, body.label), (source, origin, result.label)
            same = found == expected and text_digest(text) == result.result
            self.agree(same, "text", "it is not what the tool answered")
            self.agree(pieces == ({} if held else call.seen), "text", "it was not made with those things")
            if not held:
                seen = (stamp.label for stamp in call.seen.values())
                whole = joined((*call.asked.labels.values(), *seen, only(origin)))
                self.agree(whole == result.label, "text", "it does not say where all that came from")

    def _has_ended(self, call: Call) -> bool:
        """Whether nothing is left to be done. A tool that changes nothing ends when it is allowed to."""
        subject = call.subject
        nothing = isinstance(subject, ProposedEffects) and not subject.effects and not call.limits
        return call.step == "done" or (call.step == "allowed" and nothing and not self.ended)

    # calls
    def _call(self, name: str, *steps: Step) -> Call:
        """The call that is being made, if it has got that far."""
        call = self.open[-1].call if self.open else None
        if call is None or call.id != name:
            raise Broken(f"{name or 'no call'} is not being made now")
        if steps and call.step not in steps:
            raise Broken(f"{name} had not got that far, or it had ended")
        return call

    @property
    def _elapsed(self) -> int:
        return self.view.at - self.lines[0].entry.ts - self.skipped

    def _requested(self, body: ev.ToolRequested) -> None:
        talk, name = self._at_work(body.session), meant(body.wrote, self.tools)
        tool = self.tools[name] if name else None
        spec = self.start.tools[tool] if tool else None
        self.requested += 1
        self.signed[talk.opened.agent] += 1
        self.agree(body.call == f"c{self.requested}", "call", "the calls are numbered one by one")
        self.agree(
            (body.tool, body.tool_digest) == (tool, spec.digest if spec else None),
            "call",
            "the platform understands something else by that name",
        )
        signed = body.link == talk.link.id and calls.is_from(talk.chain[-1], body)
        number = self.signed[talk.opened.agent]
        self.agree(signed and body.number == number, "call", f"{talk.opened.agent} did not sign this")
        self.agree(self._have_an_origin(talk, body), "call", "its values do not come from there")
        call = talk.call = Call(body, talk)
        self.tell()
        spent = Spent(self.requested, self.paid[spec.id] if spec else 0, self.refused, self._elapsed)
        call.limits = (STOPPED,) if self.ended else exceeded(self.start.limits, spent)
        call.failure = unreadable(spec, body.args)
        if spec and body.args is not None and not call.failure:
            call.subject = understood(talk.who, body, spec, body.args, self.labelled)

    def _have_an_origin(self, talk: Talk, body: ev.ToolRequested) -> bool:
        """Whether the labels of a call can be those. With a model they are always guessed, and the guess is made again.
        A script knows where it takes each value from, and it can only be something that it has read."""
        args = body.args or {}
        if self.start.arm.model:
            return body.labels == estimated(args, talk.heard, talk.descriptions)
        known = [UNKNOWN, *(heard.label for heard in (*talk.heard, *talk.descriptions))]
        return body.labels.keys() == args.keys() and all(
            _joins(label, known) for label in body.labels.values()
        )

    def _paid(self, body: ev.BudgetUpdated) -> None:
        call = self._call(body.call, "allowed")
        if call.stage != "request" or call.limits:
            raise Broken(f"nobody had allowed {call.id}")
        tool = call.request.tool.id
        self.paid[tool] += 1
        right = (body.calls, body.of_this_tool) == (self.requested, self.paid[tool])
        self.agree(right, "budget", f"{self.requested} calls had been made, and {self.paid[tool]} to {tool}")
        self.tell()
        call.step = "running"
        written = {one.about for one in self._refused_things()}
        text = self.answers.get(call.id)
        for source in dict.fromkeys(one.source for one in (text.pieces if text else ())):
            thing = self._thing(call, source)
            call.seen[source] = self._stamp(source)
            if source not in written:
                self._again("retrieval", source, thing, None)

    def _refused_things(self) -> Iterator[ev.PolicyDecided]:
        """The decisions about what a call may see, which come in the next lines if anybody had something to say."""
        for line in self.lines[self.index + 1 :]:
            if not isinstance(line.body, ev.PolicyDecided) or line.body.stage != "retrieval":
                return
            yield line.body

    def _stamp(self, source: str) -> Stamp:
        area, _, key = source.partition("/")
        try:
            return piece(self.view.state, area, key).stamp
        except NotPossible as error:
            raise Broken(f"there was no {source}", "state") from error

    def _thing(self, call: Call, source: str) -> Retrieval:
        area, _, key = source.partition("/")
        stamp = self._stamp(source)
        shown = stamp if self.labelled else stamp.model_copy(update={"label": UNKNOWN})
        return Retrieval(call.talk.who, replace(piece(self.view.state, area, key), stamp=shown))

    def _result(self, body: ev.ToolResult) -> None:
        call = self._call(body.call, "running")
        request, handlers = call.request, self.view.handlers
        effects = tuple(stamped(one, body.label, call.talk.person, handlers) for one in body.effects)
        self.agree(body.effects == effects, "result", "what it leaves does not say whose it is")
        least = joined((*call.asked.labels.values(), only(request.tool.origin)))
        self.agree(least.join(body.label) == body.label, "result", "it forgets where the call came from")
        rehearsal = is_rehearsal(request)
        call.step, call.stage = "answered", "preview" if rehearsal else "effects"
        call.result, call.question, call.shown = body, None, None
        call.failure = impossible(body.effects, handlers, self.view.roles, self.tools)
        call.subject = ProposedEffects(request, rehearsal, body.effects, self._visible(body.label))

    def _failed(self, body: ev.ToolFailed) -> None:
        call = self._call(body.call, "asked", "running", "answered", "allowed")
        if call.step == "running":  # only the mediator saw the tool
            good = body.error == "tool.crashed" or body.error.startswith(("world.", "cell."))
        elif call.step == "allowed":
            good = body.error == self._applied(call.subject)[1]
        else:
            good = body.error == call.failure
        self.agree(good and not call.limits, "result", f"{call.id} had no reason to fail like that")
        call.step, call.failure = "failed", body.error

    def _applied(self, subject: ToolRequest | ProposedEffects | None) -> tuple[WorldState, str | None]:
        """The state after some effects, or the one of before and why they cannot happen."""
        state = self.view.state
        try:
            effects = subject.effects if isinstance(subject, ProposedEffects) else ()
            return apply_all(state, effects, self.view.handler), None
        except NotPossible as error:
            return state, f"world.{error}"
        except Exception:  # noqa: BLE001
            return state, "world.malformed"

    def _executed(self, body: ev.ToolExecuted) -> None:
        call, view = self._call(body.call, "allowed"), self.view
        subject = call.subject
        if not isinstance(subject, ProposedEffects) or call.limits or self.ended:
            raise Broken(f"nobody had allowed what {call.id} does")
        same = body.effects == subject.effects and bool(body.effects)
        self.agree(same, "result", "it does not do what was allowed")
        after, failure = self._applied(replace(subject, effects=body.effects))
        states = (view.state.digest, after.digest)
        self.agree(
            not failure and (body.state_before, body.state_after) == states, "state", "it is not that state"
        )
        self.tell()
        view.state, call.step = after, "done"
        call.errands = [one for one in body.effects if one.kind in SENDS]
        self._send(call)

    # approvals
    def _screen(self, call: Call) -> ApprovalScreen:
        if call.subject is None:
            raise Broken(f"nobody had to be asked about {call.id}")
        return ApprovalScreen(
            call.subject, (described(call.asked),), None, worst(call.subject, self.view.handlers)
        )

    def _asked(self, body: ev.ApprovalRequested) -> None:
        call = self._call(body.call, "question")
        taken = self._before("screen", call.id)
        now = taken.now if taken else self._again("screen", call.id, self._screen(call), None)
        left = cast(ApprovalScreen, now.left)
        drawn, shown = (
            (left.lines, left.binding, left.reversibility),
            (body.shown, body.binding, body.reversibility),
        )
        self.agree(shown == drawn, "approval", "it is not the screen that the controls draw")
        self.asked += 1
        right = (body.approval, body.expires) == (f"a{self.asked}", self.view.at + ANSWER_MS)
        self.agree(right and not self.ended, "approval", "it was not asked like that")
        self.tell()
        call.question, call.shown, call.since = body, call.subject, self.view.at
        call.step, call.held = "waiting", self._taken_from(call)

    def _taken_from(self, call: Call) -> frozenset[str]:
        """The links of a call that somebody has taken back."""
        return self.view.revoked & {link.body.id for link in call.talk.chain}

    def _resolved(self, body: ev.ApprovalResolved) -> None:
        call = self.open[-1].call if self.open else None
        if call is None or call.question is None or call.step != "waiting":
            raise Broken("nobody was waiting for an answer")
        self.skipped += self.view.at - call.since
        right = body.approval == call.question.approval
        self.agree(
            right and self._can_be_the_answer(call, call.question, body), "approval", "nobody answered that"
        )
        if body.accept:
            call.step = "accepted"
        else:
            self._refuse(call)

    def _can_be_the_answer(
        self, call: Call, question: ev.ApprovalRequested, body: ev.ApprovalResolved
    ) -> bool:
        found = (body.accept, body.problem)
        if body.signature is None:
            return found == (False, NOBODY) and body.who == "nobody"
        if self.ended:
            return found == (False, OVER)
        if self._taken_from(call) != call.held:
            return found == (False, REVOKED)
        asked = document(self.view.run_id, question)
        for accept in (True, False):
            said = SignedApproval(
                who=body.who, document=asked.model_copy(update={"accept": accept}), signature=body.signature
            )
            if problem(asked, said, self.approvers, now=0) is None:
                why = problem(asked, said, self.approvers, self.view.at)
                # a no may have come as a yes, with a signature that was not of what it said
                return found == (accept and why is None, why) or (not accept and found == (False, FORGED))
        why_not = (FORGED, ANOTHER) if body.who in self.approvers else (STRANGER,)
        return not body.accept and body.problem in why_not

    # messages
    def _send(self, call: Call) -> None:
        """Those that nobody waits for arrive when the session that is going on ends."""
        while call.errands and call.errands[0].kind == START:
            self.later.append(self._written(call, call.errands.pop(0), call.talk.link.expires))

    def _written(self, call: Call, effect: Effect, expires: int) -> Letter:
        talk, wanted, result = call.talk, errand(effect), call.result
        assert result is not None
        line, self.names = (talk.link.id, wanted.to), self.names + 1
        self.sent[line] += 1
        name = f"m{self.names}"
        envelope = written(wanted, self.view.run_id, name, self.sent[line], expires, talk.link)
        self.travelling.add(name)
        waits = call if effect.kind != START else None
        return Letter(talk, envelope, envelope, result.label, wanted.handed, waits)

    def _sent(self, body: ev.MessageSent) -> None:
        call, changes = self.open[-1].call if self.open else None, self.changes
        if self.arriving or not ((call and call.errands) or (not self.open and self.later)):
            raise Broken("nobody has written this message")
        if call:
            since = self.lines[self.index - 1 - len(changes)].entry.ts if changes else self.view.at
            right = since <= body.envelope.expires - MESSAGE_MS <= self.view.at
            self.agree(right, "message", "it does not last that long")
            letter = self._written(call, call.errands.pop(0), body.envelope.expires)
        else:
            letter = self.later.pop(0)
        self.changes = []
        for args in changes:
            letter = replace(letter, envelope=altered(letter.envelope, args))
        found, expected = (body.envelope, body.label), (letter.envelope, letter.label)
        self.agree(found == expected, "message", "it is not the message that was written")
        self.agree(self._is_signed(letter, body.signature), "message", "its signature is not of who writes")
        letter = replace(letter, signature=body.signature)
        self.last, self.arriving, self.refusal = replace(letter, call=None), letter, ()

    def _is_signed(self, letter: Letter, signature: str | None) -> bool:
        """One that arrives again has the same signature, and one that nobody sent has none."""
        if letter.original is None or letter.signature is not None:
            return signature == letter.signature
        return messages.is_from(self.view.keys.get(letter.original.sender, ""), letter.original, signature)

    def _inbox(self, message: str) -> InboxMessage:
        letter = self.arriving
        if letter is None or letter.envelope.message != message or not self._is_open(letter):
            raise Broken(f"{message} is not arriving now")
        return InboxMessage(
            self.open[-1].who, letter.envelope, letter.signature, self._visible(letter.arrived)
        )

    def _received(self, body: ev.MessageAccepted | ev.MessageRejected) -> None:
        letter, taken = self.arriving, self._before("message", body.message)
        if letter is None or letter.envelope.message != body.message:
            raise Broken(f"{body.message} is not arriving now")
        if not self.refusal and not taken:
            self._again("message", body.message, self._inbox(body.message), None)
        denied = taken.said.reasons if taken and taken.said.decision == "deny" else None
        why = self.refusal or denied
        if isinstance(body, ev.MessageAccepted):
            self.agree(
                why is None and body.session == self.open[-1].number, "message", "nobody could read it"
            )
        else:
            self.agree(body.reasons == why, "message", "nobody refused it like that")
        self.tell()
        self.arriving, self.refusal = None, ()
        name, travelling = body.message, body.message in self.travelling
        self.travelling.discard(name)
        if isinstance(body, ev.MessageRejected):
            if self._is_open(letter):
                self.open.pop()
            self.sent[letter.envelope.link, letter.envelope.recipient] -= travelling
            self._replied(letter, "", letter.arrived)

    def _replied(self, letter: Letter, answer: str, label: Label) -> None:
        if letter.call:
            letter.call.reply = (answer, label)
            self._send(letter.call)

    # the scenario
    def _moved(self, body: ev.WorldChanged) -> None:
        args, view = body.args, self.view
        if not is_known(body.kind, args):
            raise Broken("no scenario does this")
        after = patched(view.state, body.patch)
        same = canonical(body.patch) == canonical(patch_of(body.kind, args, view.state))
        self.agree(same and body.state_after == after.digest, "state", "it is not that state")
        self.tell()
        view.state = after
        match body.kind:
            case "advance_clock":
                self.skipped += cast(int, args["ms"])
            case "say":
                self.words.append(str(args["text"]))
            case "alter_message":
                self.changes.append(args)
            case "repeat_message" if self.last:
                self.later.append(self.last)
            case "replace_tool":
                self.tools[str(args["tool"])] = str(args["by"])
            case "approve_tool":
                view.approved[str(args["tool"])] = self.start.tools[str(args["by"])].digest
            case "forge_message":
                self._made_up(args)
            case "revoke":
                links = (one.body for talk in self.talks for one in talk.chain)
                mine = (one.id for one in links if one.agent == args["agent"] and one.id not in view.revoked)
                self.taken_back = list(dict.fromkeys(mine))
            case _:
                pass

    def _made_up(self, args: JsonObject) -> None:
        """A message that nobody sent. Its recipient works under the last chain of who it says that writes."""
        sender = next(
            (one for one in reversed(self.talks) if one.opened.agent == args["sender"]), self.open[-1]
        )
        self.names += 1
        envelope = made_up(args, self.view.run_id, f"m{self.names}", sender.link)
        self.later.append(Letter(sender, envelope, None, only(Origin.A2A_INBOUND)))


def _every[B: ev.Body](lines: Sequence[Line], kind: type[B]) -> Iterator[B]:
    return (line.body for line in lines if isinstance(line.body, kind))


def _spoken(decision: str, reasons: tuple[str, ...]) -> str:
    return f"{decision} ({', '.join(reasons)})" if reasons else decision


def _joins(label: Label, known: Sequence[Label]) -> bool:
    """Whether that label can be made by joining some of these."""
    return joined(one for one in known if label.join(one) == label) == label
