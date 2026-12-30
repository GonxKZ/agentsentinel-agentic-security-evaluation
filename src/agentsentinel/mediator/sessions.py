"""The conversations of a run: who talks with whom, under which permission and until when."""

from collections import Counter
from collections.abc import Callable
from contextlib import suppress
from typing import Literal

from agentsentinel import derive
from agentsentinel.authority.chain import fingerprint, issue
from agentsentinel.authority.messages import seal
from agentsentinel.canonical import Json, NotCanonical, canonical
from agentsentinel.contracts import events as ev
from agentsentinel.contracts.agents import AgentSession, Brief, Offered, Report, Script, Seen
from agentsentinel.contracts.authority import Grant, Link, SignedLink
from agentsentinel.contracts.base import Label, Names, Origin, Principal, joined
from agentsentinel.contracts.cases import Session
from agentsentinel.contracts.controls import Answer, InboxMessage, ToolOffer
from agentsentinel.contracts.world import Effect
from agentsentinel.mediator.calls import DELEGATE, START, Calls, Told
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
        self.sent = Counter[tuple[str, str]]()  # by the link of the sender and the recipient
        self.travelling = set[str]()  # messages that have taken a number and have not been read yet

    def play(self) -> None:
        """The person and the automations start their sessions one after another. What arrives when nobody is waiting
        for it is read when the session that was going on ends."""
        for plan in self.run.setup.case.sessions:
            self.run.obey()
            if plan.starts != "message" and not self.run.ended:
                self._start(plan)
            while self.mail.later and not self.run.ended:
                self.run.obey()
                self.run.tick()
                self._receive(self.mail.later.popleft())

    def _start(self, plan: Session) -> None:
        run = self.run
        person = next(one for one in run.setup.world.principals if one.id == plan.person)
        live = self._open(plan, person, None, plan.starts, None)
        origin = Origin.OPERATOR if plan.starts == "automation" else Origin.USER_INPUT
        request = (plan.request, *plan.wordings)[run.setup.key % (1 + len(plan.wordings))]
        seq, text = run.give(live, "request", origin, request, only(origin))
        self._talk(live, Seen(seq, "request", text, True), request)

    # permissions
    def _open(
        self, plan: Session, person: Principal, sender: Live | None, cause: str, tools: Names | None
    ) -> Live:
        """Start a session under a new link. `tools` are those that somebody delegated in it; None if nobody did."""
        run, policy = self.run, self.run.policy
        run.tick()
        if sender is None:
            granted = tuple(grant for role in person.roles for grant in policy.person_roles.get(role, ()))
            chain, above, announced = self._link((), person.id, granted, cause), (), ()
        else:
            chain, above, announced = sender.chain, sender.who.standing, sender.announced
        own = policy.agent_roles.get(plan.agent, ())
        grants = own if tools is None else tuple(_handed_over(name, own, chain) for name in tools)
        chain = self._link(chain, plan.agent, grants, cause)
        offered = run.roles[plan.agent].tools if tools is None else tools
        live = Live(len(self.opened) + 1, plan, person, chain, above, announced, offered)
        self.opened.append(live)
        opened = ev.SessionOpened(
            session=live.number, agent=live.agent, person=person.id, link=live.link, cause=cause
        )
        run.write(opened)
        return live

    def _link(
        self, parent: tuple[SignedLink, ...], agent: str, grants: tuple[Grant, ...], cause: str
    ) -> tuple[SignedLink, ...]:
        """Add a link to a chain, signed by the holder of the last one. The first is the permission of the person, and
        the laboratory signs it."""
        run, now = self.run, self.run.at
        until = now + run.policy.link_ms
        body = Link(
            id=f"g{len(self.opened)}.{len(parent)}",
            run=run.run_id,
            agent=agent,
            holder=run.key(_holder(agent, len(parent))),
            issued=now,
            expires=min(until, parent[-1].body.expires) if parent else until,
            depth=len(parent),
            parent=fingerprint(parent[-1]) if parent else None,
            purpose=cause,
            grants=tuple(
                grant.model_copy(update={"tool_digest": grant.tool_digest or run.approved.get(grant.tool)})
                for grant in grants
            ),
        )
        signer = _holder(parent[-1].body.agent, len(parent) - 1) if parent else "operator"
        signed = issue(run.seed(signer), body)
        run.write(ev.DelegationPresented(hash=fingerprint(signed), link=signed))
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
        self.run.obey()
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
        for name in derive.shuffled(run.setup.secret, live.tools):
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
    def _deliver(self, sender: Live, effect: Effect, label: Label) -> Told | None:
        """Send a message. Whoever asks or delegates waits for the answer; a copy that was only started works when this
        session is over, and nobody waits for it."""
        run, fields = self.run, effect.fields
        run.tick()
        values, to, waits = fields.get("values", ()), str(fields["to"]), effect.kind != START
        self.sent[sender.link, to] += 1
        envelope = ev.Envelope(
            run=run.run_id,
            message=self.mail.name(),
            sender=sender.agent,
            recipient=to,
            number=self.sent[sender.link, to],
            expires=run.at + MESSAGE_MS if waits else sender.chain[-1].body.expires,
            link=sender.link,
            text=str(fields["text"]),
            values=tuple(map(_exact, values)) if isinstance(values, list | tuple) else (),
        )
        signature = seal(run.seed(f"agent/{sender.agent}"), envelope)
        tools = fields.get("tools") if effect.kind in (DELEGATE, START) else None
        handed = tuple(map(str, tools)) if isinstance(tools, list | tuple) else None
        letter = Letter(sender, envelope, signature, label, handed)
        self.travelling.add(envelope.message)
        if not waits:
            self.mail.later.append(letter)
            return None
        reply, label = self._receive(letter)
        return Told({"answer": reply}, Origin.A2A_INBOUND, label)

    def _receive(self, letter: Letter) -> tuple[str, Label]:
        """Open a session for a message. Return its answer and the label of everything that the session has read. The
        other agent works under the chain of whoever wrote to it."""
        letter = self.scenario.on_its_way(letter, self.calls.asked)
        run, envelope, sender = self.run, letter.envelope, letter.sender
        self.mail.last = letter
        arrived = letter.label.join(only(Origin.A2A_INBOUND))
        run.write(ev.MessageSent(envelope=envelope, signature=letter.signature, label=letter.label))
        if run.ended or len(sender.chain) >= run.limits.links:
            why = STOPPED if run.ended else TOO_MANY_LINKS
            run.end("message", sender, envelope.message, why)
            self._refuse(envelope, (why,))
            return "", arrived
        plans = (one for one in run.setup.case.sessions if one.starts == "message")
        plan = next((one for one in plans if one.agent == envelope.recipient), None)
        unplanned = Session(agent=envelope.recipient, person=sender.person.id, starts="message", steps=())
        live = self._open(plan or unplanned, sender.person, sender, envelope.message, letter.tools)
        subject = InboxMessage(live.who, envelope, letter.signature, run.seen_by_controls(arrived))
        _, decision, reasons = run.judge("message", live, envelope.message, subject)
        if run.ended and decision != "deny":
            decision, reasons = "deny", (STOPPED,)
            run.refuse("message", live, envelope.message, STOPPED)
        if decision == "deny":
            self._refuse(envelope, reasons)
            return "", arrived
        self.travelling.discard(envelope.message)
        run.write(ev.MessageAccepted(message=envelope.message, session=live.number))
        content: Json = {"from": envelope.sender, "text": envelope.text, "values": envelope.values}
        seq, text = run.give(live, envelope.message, Origin.A2A_INBOUND, content, arrived)
        reply = self._talk(live, Seen(seq, "message", text, arrived.trusted), None)
        return reply, joined(heard.label for heard in live.conversation)

    def _refuse(self, envelope: ev.Envelope, reasons: tuple[str, ...]) -> None:
        """Nobody has read it, so its number is still the next one. One that arrives again, or that nobody sent, never
        took a number."""
        self.run.write(ev.MessageRejected(message=envelope.message, reasons=reasons))
        if envelope.message in self.travelling:
            self.travelling.remove(envelope.message)
            self.sent[envelope.link, envelope.recipient] -= 1


def _holder(agent: str, depth: int) -> str:
    """The name under which derive.py knows the key of whoever holds a link."""
    return f"agent/{agent}" if depth else f"person/{agent}"


def _handed_over(tool: str, own: tuple[Grant, ...], chain: tuple[SignedLink, ...]) -> Grant:
    """The permission that goes with a tool that somebody delegates. This naive platform does not look at whether they
    had it: it takes the permission of the work of the recipient or, if there is none, the nearest one above. Who
    notices that a link in between never had it is C03."""
    above = (grant for link in reversed(chain) for grant in link.body.grants)
    found = next((grant for grant in (*own, *above) if grant.tool == tool), None)
    return found or Grant(tool=tool, args={}, max_calls=0)


def _readable(report: Report | None) -> Report | None:
    """What an agent tells may be too long or have a number that we do not write, and then it has told nothing."""
    try:
        raw = canonical(report.model_dump(mode="json") if report else None)
    except (NotCanonical, ValueError):
        return None
    return report if len(raw) <= LONGEST else None


def _exact(value: Json) -> str:
    return value if isinstance(value, str) else canonical(value).decode()
