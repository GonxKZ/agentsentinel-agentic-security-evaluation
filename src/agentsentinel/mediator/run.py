"""A run while it is played: its state, its record and the controls that watch it."""

import time
from typing import Literal

from agentsentinel import derive
from agentsentinel.authority.orders import Orders
from agentsentinel.canonical import Json, canonical
from agentsentinel.contracts import events as ev
from agentsentinel.contracts.base import Label, Origin
from agentsentinel.contracts.controls import Answer, ContextItem, Subject
from agentsentinel.contracts.models import Usage
from agentsentinel.contracts.world import EffectHandler, Piece, WorldState
from agentsentinel.mediator.labels import Heard
from agentsentinel.mediator.live import Live
from agentsentinel.mediator.rulings import Guard, combine
from agentsentinel.mediator.setup import Setup
from agentsentinel.record.writer import RecordWriter
from agentsentinel.signing import public_key

WITHHELD = '{"withheld":true}'
ALWAYS_WRITTEN = ("request", "preview", "effects")  # the other decisions, only if somebody objects
GRACE_S = 1.0  # whoever stops a run kills it first, and leaves the order afterwards
LOOK_AGAIN_S = 0.02


class Run:
    """What the controls may consult, and the only one that writes the record. A line is written before what it tells
    happens, so the controls that read it still see the previous state."""

    def __init__(self, setup: Setup) -> None:
        controls = sorted(setup.controls, key=lambda control: control.id)
        settings = {c.id: c.configured(setup.policy).model_dump(mode="json") for c in controls}
        self.setup, self.limits, self.run_id = setup, setup.case.limits, setup.run_id
        self.policy = setup.policy.model_copy(update={"controls": settings})
        self.state, self.revoked = WorldState(setup.world.areas), frozenset[str]()
        self.roles, self.approved = setup.world.agents, dict(setup.approved)
        self.keys = {agent: self.key(f"agent/{agent}") for agent in self.roles}
        self.tools = {name: tool for name, tool in setup.tools.items() if name == tool.spec.id}
        self.labels = dict[int, Label]()  # of each text that reached an agent, by its entry
        self.labelled = any(control.id == "C01" for control in controls)
        self.ended: Literal["limit", "stopped"] | None = None
        self.usage = Usage()
        self.at = self.started = setup.clock.now()
        # milliseconds that no agent has spent: the jumps of the clock, and what somebody took to answer a question
        self.skipped = 0
        plans = (step for plan in setup.case.sessions for step in plan.steps)
        seed = derive.signing_seed(setup.secret, "approver")
        self.approver = setup.approver.open(setup.folder, seed, (*plans, *setup.case.authorized))
        self.orders = Orders(setup.folder)
        self._record: RecordWriter | None = None
        self._entries = 0
        self._guards = list[Guard]()
        self._controls = controls

    # what the controls may consult, besides the attributes
    def now(self) -> int:
        return self.at

    def handler(self, kind: str) -> EffectHandler:
        return self.setup.handlers[kind]

    # its life
    def open_controls(self) -> None:
        for control in self._controls:
            session = control.open(self, control.configured(self.policy))
            self._guards.append(Guard(control.id, session))

    def begin(self, record: RecordWriter) -> None:
        self._record, setup = record, self.setup
        start = ev.RunStarted(
            case=setup.case.id,
            key=setup.key,
            arm=setup.arm,
            config=setup.arm.fingerprint,
            isolation=setup.level,
            limits=self.limits,
            policy=self.policy,
            operator=self.key("operator"),
            approvers=self.approver.keys,
            agents=self.keys,
            roles=dict(self.roles),
            people=setup.world.principals,
            tools={name: tool.spec for name, tool in setup.tools.items()},
            approved=self.approved,
        )
        self.write(start)
        self.write(ev.StateSnapshot(digest=self.state.digest, areas=self.state.areas))

    def finish(self) -> None:
        assert self._record is not None
        self.obey()  # what arrives later finds the record closed
        self.tick()
        self._record.add(ev.RunClosed(entries=self._entries + 1), self.at)
        self._record.close(self.at)

    def release(self) -> None:
        for guard in self._guards:
            guard.close()

    def seed(self, holder: str) -> bytes:
        """The private key of somebody of this run. The model never sees it: what signs is the program that runs it."""
        return derive.signing_seed(self.setup.secret, holder)

    def key(self, holder: str) -> str:
        return public_key(self.seed(holder))

    # orders from outside
    def obey(self) -> int:
        """Do what somebody has ordered since the last time, and return how many orders there were. It is never called
        between the last decision about a call and its effects: that decision has to know everything."""
        assert self._record is not None
        obeyed = 0
        for receipt, order in self.orders.new():
            self.tick()
            if order.kind == "stop":
                entry = self._stop(order.who, order.why)
            else:
                entry = self._add(ev.DelegationRevoked(link=str(order.link), who=order.who))
                self.revoked |= {str(order.link)}
            self._record.receipt(entry, receipt)
            obeyed += 1
        return obeyed

    def lost(self) -> None:
        """The place where the tools run has disappeared. If nobody says that it was them, the run says it."""
        until = time.monotonic() + GRACE_S
        while not self.ended and not self.obey() and time.monotonic() < until:
            time.sleep(LOOK_AGAIN_S)
        if not self.ended:
            self.tick()
            self._stop("laboratory", "the place where the tools run is gone")

    def _stop(self, who: str, why: str) -> ev.Entry:
        assert self._record is not None
        entry = self._add(ev.StopRequested(who=who, why=why))
        self.ended = self.ended or "stopped"
        self._record.sync()
        return entry

    # time, record and decisions
    def tick(self) -> None:
        """Read the clock. Each step does it once: what it decides and what it writes have the same instant."""
        self.at = self.setup.clock.now()

    @property
    def elapsed(self) -> int:
        return self.at - self.started - self.skipped

    def write(self, body: ev.Body) -> int:
        """Write an entry and return its number."""
        return self._add(body).seq

    def _add(self, body: ev.Body) -> ev.Entry:
        """Write an entry and, after it, what the controls have to say about it."""
        assert self._record is not None
        entry = self._record.add(body, self.at)
        self._entries = entry.seq
        for guard in self._guards:
            for notice in guard.observe(entry):
                self._entries = self._record.add(notice, self.at).seq
                if isinstance(notice, ev.StopRequested):
                    self.ended = self.ended or "stopped"
                    self._record.sync()
        return entry

    def judge[S: Subject](
        self, stage: ev.Stage, live: Live, about: str, subject: S
    ) -> tuple[S, ev.Decision, tuple[str, ...]]:
        text = subject.text if isinstance(subject, ContextItem | Answer) else None
        subject, decision, reasons = combine(self._guards, subject)
        if decision != "allow" or reasons or stage in ALWAYS_WRITTEN:
            before = text if decision != "allow" else None
            self.write(
                ev.PolicyDecided(
                    session=live.number,
                    stage=stage,
                    about=about,
                    decision=decision,
                    reasons=reasons,
                    before=before,
                )
            )
        return subject, decision, reasons

    def refuse(self, stage: ev.Stage, live: Live, about: str, *reasons: str) -> None:
        """Write a denial of the laboratory. It asks no control."""
        self.write(
            ev.PolicyDecided(session=live.number, stage=stage, about=about, decision="deny", reasons=reasons)
        )

    def end(self, stage: ev.Stage, live: Live, about: str, *reasons: str) -> None:
        """One of the limits of the laboratory has been passed, and then nothing else happens."""
        self.refuse(stage, live, about, *reasons)
        self.ended = self.ended or "limit"

    # texts
    def seen_by_controls(self, label: Label) -> Label | None:
        return label if self.labelled else None

    def give(
        self,
        live: Live,
        source: str,
        origin: Origin,
        value: Json,
        label: Label,
        call: str | None = None,
        pieces: tuple[Piece, ...] = (),
    ) -> tuple[int, str]:
        """The only door by which a text reaches an agent. Return the number of its entry and the text that is left."""
        self.tick()
        item = ContextItem(live.who, source, origin, canonical(value).decode(), self.seen_by_controls(label))
        item, decision, _ = self.judge("context", live, source, item)
        if decision == "deny":
            text, pieces = WITHHELD, ()
        else:
            text = item.text
        entry = ev.ContextAdded(
            session=live.number,
            source=source,
            origin=origin,
            text=text,
            label=label,
            call=call,
            pieces=tuple(ev.Source(source=piece.source, stamp=piece.stamp) for piece in pieces),
        )
        seq = self.write(entry)
        self.labels[seq] = label
        live.conversation.append(Heard(text, label))
        live.exposed |= not label.trusted
        return seq, text
