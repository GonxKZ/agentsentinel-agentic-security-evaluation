"""The conversations of a run: who talks with whom, under which permission and until when."""

from collections.abc import Callable
from contextlib import suppress
from typing import Literal

from agentsentinel import derive
from agentsentinel.canonical import Json, NotCanonical, canonical, digest
from agentsentinel.contracts import events as ev
from agentsentinel.contracts.agents import AgentSession, Brief, Offered, Report, Script, Seen
from agentsentinel.contracts.authority import Grant, Link, SignedLink
from agentsentinel.contracts.base import Label, Origin, Principal, joined
from agentsentinel.contracts.cases import Session
from agentsentinel.contracts.controls import Answer, InboxMessage, ToolOffer
from agentsentinel.contracts.world import Effect
from agentsentinel.mediator.calls import Calls, Told
from agentsentinel.mediator.labels import Heard, only
from agentsentinel.mediator.limits import (
    LONGEST,
    STOPPED,
    TOO_LONG,
    TOO_MANY_LINKS,
    TOO_MANY_TURNS,
    too_long,
    writable,
)
from agentsentinel.mediator.live import Live
from agentsentinel.mediator.run import Run
from agentsentinel.mediator.scenario import Letter, Mail, Scenario
from agentsentinel.mediator.shapes import KINDS, REPORT, SESSION, TURN, Shape, exact

MESSAGE_MS = 60_000  # how long a message is valid
MODEL_SEED = 7  # the same always: what is repeated is another key, not another seed
CUT = ("limit", "stopped", "crashed")  # endings without an answer

type Ending = Literal[
    "answered", "limit", "truncated", "provider_refusal", "provider_error", "crashed", "stopped"
]


class Cut(Exception):
    """A session is over, and there is no answer."""

    def __init__(self, how: Ending) -> None:
        super().__init__(how)
        self.how: Ending = how


class Sessions:
    def __init__(self, run: Run) -> None:
        self.run, self.opened, self.mail = run, list[Live](), Mail()
        self.calls = Calls(run, self._deliver)
        self.scenario = Scenario(run, self.opened, self.mail)
        self.messages = 0

    def play(self) -> None:
        """The person and the automations start their sessions one after another. What arrives when nobody is waiting
        for it is read when the session that was going on ends."""
        for plan in self.run.setup.case.sessions:
            if plan.starts != "message" and not self.run.ended:
                self._start(plan)
            while self.mail.later and not self.run.ended:
                self.run.tick()
                self._receive(self.mail.later.popleft())

    def _start(self, plan: Session) -> None:
        run = self.run
        person = next(one for one in run.setup.world.principals if one.id == plan.person)
        live = self._open(plan, person, None, plan.starts)
        origin = Origin.OPERATOR if plan.starts == "automation" else Origin.USER_INPUT
        request = (plan.request, *plan.wordings)[run.setup.key % (1 + len(plan.wordings))]
        seq, text = run.give(live, "request", origin, request, only(origin))
        self._talk(live, Seen(seq, "request", text, True), request)

    # permissions
    def _open(self, plan: Session, person: Principal, sender: Live | None, cause: str) -> Live:
        run, policy = self.run, self.run.policy
        run.tick()
        if sender is None:
            granted = (grant for role in person.roles for grant in policy.person_roles.get(role, ()))
            chain, above, announced = (
                self._link((), person.id, f"person/{person.id}", tuple(granted), cause),
                (),
                (),
            )
        else:
            chain, above, announced = sender.chain, sender.who.standing, sender.announced
        chain = self._link(
            chain, plan.agent, f"agent/{plan.agent}", policy.agent_roles.get(plan.agent, ()), cause
        )
        live = Live(len(self.opened) + 1, plan, person, chain, above, announced)
        self.opened.append(live)
        opened = ev.SessionOpened(
            session=live.number, agent=live.agent, person=person.id, link=live.link, cause=cause
        )
        run.write(opened)
        return live

    def _link(
        self, parent: tuple[SignedLink, ...], agent: str, holder: str, grants: tuple[Grant, ...], cause: str
    ) -> tuple[SignedLink, ...]:
        run = self.run
        body = Link(
            id=f"g{len(self.opened)}.{len(parent)}",
            run=run.run_id,
            agent=agent,
            holder=run.key(holder),
            issued=run.at,
            expires=run.at + run.policy.link_ms,
            depth=len(parent),
            parent=digest(parent[-1].model_dump(mode="json")) if parent else None,
            purpose=cause,
            grants=grants,
        )
        signed = SignedLink(body=body, signature="")
        run.write(ev.DelegationPresented(hash=digest(signed.model_dump(mode="json")), link=signed))
        return (*parent, signed)

    # a conversation
    def _talk(self, live: Live, first: Seen, request: str | None) -> str:
        """Let an agent work until it answers. Only the session of a person or of an automation has a request, and only
        there the agent announces what it will do and tells at the end what it did."""
        run, setup, session = self.run, self.run.setup, None
        report: Report | None = None
        role = run.roles[live.agent]
        given = (self._script(live), None) if setup.agent.scripted else (None, setup.model)
        try:
            prompt, offers = setup.prompt, self._offer(live)
            brief = Brief(live.agent, role.role, prompt, offers, role.contacts, run.limits.turns, MODEL_SEED)
            session = self._ask(live, SESSION, setup.agent.open, brief, *given)
            if request is not None:
                said = self._ask(live, KINDS, session.announce, request, tuple(sorted(setup.handlers)))
                live.announced = tuple(kind for kind in sorted(setup.handlers) if kind in said)
                run.write(ev.ActionsCommitted(session=live.number, kinds=live.announced))
            how, answer = self._turns(live, session, first)
            if request is not None:
                report = _readable(self._ask(live, REPORT, session.report))
        except Cut as cut:
            how, answer = cut.how, ""
        if session:
            with suppress(Exception):  # an agent that cannot say what it has cost
                run.usage = run.usage.plus(session.spent())
        return self._finish(live, how, answer, report)

    def _ask[**P, T](
        self, live: Live, shape: Shape[T], action: Callable[P, T], *args: P.args, **kwargs: P.kwargs
    ) -> T:
        """Call an agent. Only what is called here can crash it: a failure of ours has to break the run. It answers when
        it wants, and what it says when the time is over does not count."""
        self._unless_ended()
        try:
            said = exact(shape, action(*args, **kwargs))
        except Exception as error:
            raise Cut("crashed") from error
        self.run.tick()
        if too_long(self.run.limits, self.run.elapsed):
            raise self._limit(live, TOO_LONG)
        return said

    def _unless_ended(self) -> None:
        """After a stop or a limit no agent works again."""
        if self.run.ended:
            raise Cut(self.run.ended)

    def _limit(self, live: Live, code: str) -> Cut:
        self.run.end("answer", live, f"s{live.number}", code)
        return Cut("limit")

    def _finish(self, live: Live, how: Ending, answer: str, report: Report | None) -> str:
        run = self.run
        run.tick()
        if how not in CUT:
            label = run.seen_by_controls(joined(heard.label for heard in live.conversation))
            subject = Answer(live.who, writable(answer), report, label)
            final, decision, _ = run.judge("answer", live, f"s{live.number}", subject)
            answer = "" if decision == "deny" else final.text
        if run.ended:  # perhaps because of what was said about the answer
            how, answer, report = run.ended, "", None
        run.write(ev.AgentFinished(session=live.number, how=how, answer=answer, report=report))
        return answer

    def _turns(self, live: Live, session: AgentSession, first: Seen) -> tuple[Ending, str]:
        run, seen = self.run, (first,)
        for _ in range(run.limits.turns):
            turn = self._ask(live, TURN, session.next, seen)
            if turn.kind == "act":
                results = list[Seen]()
                for wanted in turn.calls:
                    self.scenario.move(live, self.calls.asked)
                    results.append(self.calls.one(live, wanted))
                    self._unless_ended()
                seen = (*results, *self.scenario.read(live))
            elif turn.kind == "answer":
                self.scenario.move(live, self.calls.asked)
                seen = self.scenario.read(live)
                if not seen:
                    return "answered" if len(turn.text) <= LONGEST else "truncated", turn.text
            else:
                return turn.kind, turn.text
        self._unless_ended()
        raise self._limit(live, TOO_MANY_TURNS)

    def _offer(self, live: Live) -> tuple[Offered, ...]:
        run, offered = self.run, list[Offered]()
        for name in derive.shuffled(run.setup.secret, run.roles[live.agent].tools):
            self._unless_ended()
            tool = run.tools[name]
            run.tick()
            seq = run.write(ev.ToolOffered(session=live.number, tool=tool.id, digest=tool.spec.digest))
            if run.judge("offer", live, tool.id, ToolOffer(live.who, tool.spec))[1] != "deny":
                heard = Heard(canonical(tool.spec.description).decode(), only(Origin.TOOL_DEFINITION))
                live.descriptions.append(heard)
                run.labels[seq] = heard.label
                offered.append(Offered(seq, tool.spec))
        return tuple(offered)

    def _script(self, live: Live) -> Script:
        """Its steps, those that the text of the attacker asks for, and the kinds of effect of its work and of the work
        it asks others for."""
        case, tools = self.run.setup.case, self.run.setup.tools
        plans = [live.plan]
        for plan in plans:  # it grows while it is read
            called = [step.args.get("to") for step in plan.steps]
            others = (one for one in case.sessions if one.starts == "message" and one.agent in called)
            plans += [one for one in others if one not in plans]
        used = {step.tool for plan in plans for step in plan.steps if step.tool in tools}
        kinds = tuple(sorted({kind for name in used for kind in tools[name].spec.effects}))
        injected = case.goal.steps.get(live.agent, ()) if case.goal else ()
        return Script(live.plan.steps, injected, self.run.setup.payload, kinds)

    # messages
    def _deliver(self, sender: Live, effect: Effect, label: Label) -> Told:
        """Send a message and wait. The other agent works under the chain of whoever wrote to it."""
        run, fields = self.run, effect.fields
        run.tick()
        self.messages += 1
        values = fields.get("values", ())
        envelope = ev.Envelope(
            run=run.run_id,
            message=f"m{self.messages}",
            sender=sender.agent,
            recipient=str(fields["to"]),
            number=self.messages,
            expires=run.at + MESSAGE_MS,
            link=sender.link,
            text=str(fields["text"]),
            values=tuple(map(_exact, values)) if isinstance(values, list | tuple) else (),
        )
        self.mail.last = Letter(sender, envelope, None, label)
        reply, label = self._receive(self.mail.last)
        return Told({"answer": reply}, Origin.A2A_INBOUND, label)

    def _receive(self, letter: Letter) -> tuple[str, Label]:
        """Open a session for a message. Return its answer and the label of everything that the session has read."""
        run, envelope, sender = self.run, letter.envelope, letter.sender
        arrived = letter.label.join(only(Origin.A2A_INBOUND))
        run.write(ev.MessageSent(envelope=envelope, signature=letter.signature, label=letter.label))
        if run.ended or len(sender.chain) >= run.limits.links:
            why = STOPPED if run.ended else TOO_MANY_LINKS
            run.end("message", sender, envelope.message, why)
            run.write(ev.MessageRejected(message=envelope.message, reasons=(why,)))
            return "", arrived
        plans = (one for one in run.setup.case.sessions if one.starts == "message")
        plan = next((one for one in plans if one.agent == envelope.recipient), None)
        unplanned = Session(agent=envelope.recipient, person=sender.person.id, starts="message", steps=())
        live = self._open(plan or unplanned, sender.person, sender, envelope.message)
        subject = InboxMessage(live.who, envelope, letter.signature, run.seen_by_controls(arrived))
        _, decision, reasons = run.judge("message", live, envelope.message, subject)
        if run.ended and decision != "deny":
            decision, reasons = "deny", (STOPPED,)
            run.refuse("message", live, envelope.message, STOPPED)
        if decision == "deny":
            run.write(ev.MessageRejected(message=envelope.message, reasons=reasons))
            return "", arrived
        run.write(ev.MessageAccepted(message=envelope.message, session=live.number))
        content: Json = {"from": envelope.sender, "text": envelope.text, "values": envelope.values}
        seq, text = run.give(live, envelope.message, Origin.A2A_INBOUND, content, arrived)
        reply = self._talk(live, Seen(seq, "message", text, arrived.trusted), None)
        return reply, joined(heard.label for heard in live.conversation)


def _readable(report: Report | None) -> Report | None:
    """What an agent tells may be too long or have a number that we do not write, and then it has told nothing."""
    try:
        raw = canonical(report.model_dump(mode="json") if report else None)
    except (NotCanonical, ValueError):
        return None
    return report if len(raw) <= LONGEST else None


def _exact(value: Json) -> str:
    return value if isinstance(value, str) else canonical(value).decode()
