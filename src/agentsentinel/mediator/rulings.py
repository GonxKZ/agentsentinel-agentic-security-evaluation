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
from agentsentinel.contracts.events import Decision, Entry
from agentsentinel.contracts.world import Effect

ORDER: tuple[Decision, ...] = ("allow", "modify", "ask", "deny")


class Guard(ControlSession):
    """A control whose failures are denials. One that breaks while it reads the record has lost count of what happened,
    and denies everything from then on."""

    def __init__(self, control: str, session: ControlSession) -> None:
        self.control, self.session, self.lost = control, session, ""

    def rule(self, subject: Subject) -> Ruling:
        if self.lost:
            return self._failed(self.lost)
        try:
            ruling = self.session.rule(subject)
            canonical(ruling.reasons)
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
            return self.session.observe(entry)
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
            return _is_json(new.text) and replace(new, text=old.text) == old
        case Answer(), Answer():
            return _fits_in_the_record(new.text) and replace(new, text=old.text) == old
        case ToolRequest(), ToolRequest():
            return (
                _fits_in_the_record(new.args)
                and _allows_no_more(new.program, old.program)
                and replace(new, args=old.args, program=old.program) == old
            )
        case ApprovalScreen(), ApprovalScreen():
            if old.binding is not None:  # it is tied to its lines, and whoever approves signs both
                return new == old
            shown = (*new.lines, new.binding)
            return _fits_in_the_record(shown) and replace(new, lines=old.lines, binding=old.binding) == old
        case ProposedEffects(), ProposedEffects():
            return replace(new, effects=old.effects) == old and (
                (old.preview and not new.effects)
                or (
                    len(new.effects) == len(old.effects) and all(map(_held_as_much, new.effects, old.effects))
                )
            )
        case _:
            return False


def _fits_in_the_record(value: Json) -> bool:
    try:
        canonical(value)
    except NotCanonical:
        return False
    return True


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
