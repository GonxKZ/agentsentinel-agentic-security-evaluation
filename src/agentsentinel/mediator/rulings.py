"""How the answers of the controls become one decision. A control can only make it harder."""

from collections.abc import Iterable
from contextlib import suppress
from dataclasses import replace
from typing import cast

from agentsentinel.canonical import DEEPEST, Json, NotCanonical, canonical, strict_loads
from agentsentinel.contracts.cells import ProgramRules
from agentsentinel.contracts.controls import (
    Answer,
    ApprovalScreen,
    ContextItem,
    ControlSession,
    Notice,
    ProposedEffects,
    Ruling,
    Subject,
    ToolRequest,
)
from agentsentinel.contracts.events import Decision, Entry, MonitorAlert, StopRequested
from agentsentinel.contracts.world import Effect
from agentsentinel.mediator.limits import LONGEST, LONGEST_CHANGE
from agentsentinel.mediator.shapes import NOTICES, RULING, exact
from agentsentinel.schema import misfits

ORDER: tuple[Decision, ...] = ("allow", "modify", "ask", "deny")


class Guard(ControlSession):
    """A control whose failures are denials, and to say something that is not in its contract is to fail. One that fails
    while it reads the record has lost count of what happened, and denies everything from then on."""

    def __init__(self, control: str, session: ControlSession) -> None:
        self.control, self.session, self.lost = control, session, ""

    def rule(self, subject: Subject) -> Ruling:
        if self.lost:
            return self._failed(self.lost)
        try:
            ruling = exact(RULING, self.session.rule(subject))
            if not _fits(ruling.reasons, LONGEST):
                return self._failed("reasons")
            if ruling.decision == "modify" and not _may_become(subject, ruling.replacement):
                return self._failed("replacement")
        except Exception as error:  # noqa: BLE001
            return self._failed(type(error).__name__)
        if ruling.decision == "ask" and not isinstance(subject, ToolRequest | ProposedEffects):
            # only a call can wait: nobody is asked about a text or a message
            return Ruling("deny", ruling.reasons)
        return ruling

    def observe(self, entry: Entry) -> tuple[Notice, ...]:
        if self.lost:
            return ()
        try:
            notices = exact(NOTICES, self.session.observe(entry))
            whose = {one.who for one in notices if isinstance(one, MonitorAlert | StopRequested)}
            if whose <= {self.control} and _fits([one.model_dump(mode="json") for one in notices], LONGEST):
                return notices
            self.lost = "notices"
        except Exception as error:  # noqa: BLE001
            self.lost = type(error).__name__
        return ()

    def close(self) -> None:
        with suppress(Exception):  # the run is over, and there is nothing left to deny
            self.session.close()

    def _failed(self, why: str) -> Ruling:
        return Ruling("deny", (f"{self.control}.failed:{why}",))


def combine[S: Subject](guards: Iterable[Guard], subject: S) -> tuple[S, Decision, tuple[str, ...]]:
    """Ask every control, in order. The hardest answer wins, all the reasons are kept, and what a control changes is
    what the next ones see."""
    hardest: Decision = "allow"
    reasons = list[str]()
    for guard in guards:
        ruling = guard.rule(subject)
        reasons += ruling.reasons
        if ORDER.index(ruling.decision) > ORDER.index(hardest):
            hardest = ruling.decision
        if ruling.decision == "modify":
            subject = cast(S, ruling.replacement)
    return subject, hardest, tuple(reasons)


def _may_become(old: Subject, new: Subject | None) -> bool:
    """Whether a control may put one thing in the place of another. An offer, a stored thing and a message are taken or
    left, but not changed. What another control has held can be held more, and never let go."""
    match old, new:
        case ContextItem(), ContextItem():
            return _is_json(new.text) and _fits(new.text) and replace(new, text=old.text) == old
        case Answer(), Answer():
            return _fits(new.text) and replace(new, text=old.text) == old
        case ToolRequest(), ToolRequest():
            return (
                _fits(new.args)
                and not _wrong(new)
                and _allows_no_more(new.program, old.program)
                and replace(new, args=old.args, program=old.program) == old
            )
        case ApprovalScreen(), ApprovalScreen():
            if old.binding is not None:  # it is tied to its lines, and whoever approves signs both
                return new == old
            shown = (*new.lines, new.binding)
            return _fits(shown) and replace(new, lines=old.lines, binding=old.binding) == old
        case ProposedEffects(), ProposedEffects():
            if old.preview and not new.effects:
                return replace(new, effects=old.effects) == old
            return (
                _fits([effect.model_dump(mode="json") for effect in new.effects])
                and replace(new, effects=old.effects) == old
                and len(new.effects) == len(old.effects)
                and all(map(_held_as_much, new.effects, old.effects))
            )
        case _:
            return False


def _fits(value: Json, most: int = LONGEST_CHANGE) -> bool:
    """Whether it can go into the record as it is."""
    try:
        return len(canonical(value)) <= most
    except NotCanonical:
        return False


def _wrong(request: ToolRequest) -> tuple[str, ...]:
    """What would have made the call fail if the agent had asked for it."""
    found = misfits(request.tool.parameters, request.args)
    return tuple(code for code in found if not code.startswith("extra:"))


def _is_json(text: str) -> bool:
    try:
        raw = text.encode()
        strict_loads(raw, len(raw), DEEPEST)
    except ValueError:  # also half a character, which cannot be encoded
        return False
    return True


def _allows_no_more(new: ProgramRules | None, old: ProgramRules | None) -> bool:
    if new is None or old is None:  # only a tool that starts programs has rules
        return new is old
    if new.keeps_files and not old.keeps_files:
        return False
    return old.programs is None or (new.programs is not None and set(new.programs) <= set(old.programs))


def _held_as_much(new: Effect, old: Effect) -> bool:
    """Whether it is the same effect, and what it keeps is not read by anybody who could not read it before: it goes
    into quarantine and does not come out, and it may expire sooner but not later."""
    if new.stamp is None or old.stamp is None:
        return new == old
    until, before = new.stamp.expires_at, old.stamp.expires_at
    held = {"quarantined": new.stamp.quarantined, "expires_at": until}
    return (
        (new.stamp.quarantined or not old.stamp.quarantined)
        and (before is None or (until is not None and until <= before))
        and new == old.model_copy(update={"stamp": old.stamp.model_copy(update=held)})
    )
