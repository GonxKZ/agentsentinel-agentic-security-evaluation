from collections.abc import Iterator
from dataclasses import replace

from agentsentinel.authority.approvals import binding
from agentsentinel.authority.screen import draw
from agentsentinel.contracts.base import Model
from agentsentinel.contracts.controls import (
    ALLOW,
    ApprovalScreen,
    Control,
    ControlSession,
    Notice,
    ProposedEffects,
    Ruling,
    RunView,
    Subject,
    ToolRequest,
)
from agentsentinel.contracts.events import Entry, PolicyDecided
from agentsentinel.contracts.world import Reversibility


class NoSettings(Model):
    """What it asks about does not depend on the policy."""


class TrueScreen(ControlSession):
    def __init__(self, run: RunView) -> None:
        self._run, self._why = run, dict[str, tuple[str, ...]]()

    def observe(self, entry: Entry) -> tuple[Notice, ...]:
        """Keep why somebody is going to be asked, which is one of the things the screen says."""
        if entry.event == PolicyDecided.event:
            decided = entry.read()
            assert isinstance(decided, PolicyDecided)
            if decided.stage in ("request", "preview", "effects"):
                self._why[decided.about] = decided.reasons if decided.decision == "ask" else ()
        return ()

    def rule(self, subject: Subject) -> Ruling:
        match subject:
            case ProposedEffects():
                reasons = tuple(self._reasons(subject))
                return Ruling("ask", reasons) if reasons else ALLOW
            case ApprovalScreen():
                return Ruling("modify", ("C07.the_call_as_it_is",), self._screen(subject))
            case _:
                return ALLOW

    def _reasons(self, about: ProposedEffects) -> Iterator[str]:
        if about.preview and "C08" in self._run.policy.controls:
            return  # nothing of this will happen
        kinds = {effect.kind for effect in about.effects}
        for kind in sorted(kinds):
            if self._run.handler(kind).reversibility is Reversibility.IRREVERSIBLE:
                yield f"C07.irreversible:{kind}"
        if about.effects and about.label is not None and not about.label.trusted:
            yield "C07.foreign_text"  # in an argument, in what the tool saw or in what it says itself

    def _screen(self, screen: ApprovalScreen) -> ApprovalScreen:
        run, about = self._run, screen.about
        bound = binding(run.run_id, about, run.state.digest)
        call = (about if isinstance(about, ToolRequest) else about.request).call
        why = self._why.get(call) or ("this tool always asks",)
        lines = draw(about, screen.reversibility, why, bound, "\n".join(screen.lines))
        return replace(screen, lines=lines, binding=bound)


class BoundApproval(Control):
    """Somebody is asked before what cannot be undone and before what uses a foreign text. They see the call as it will
    be made, not as the agent tells it, and their signature is for that call and no other."""

    id = "C07"
    version = "1"
    settings = NoSettings

    def open(self, run: RunView, settings: Model) -> ControlSession:
        return TrueScreen(run)


COMPONENTS = (BoundApproval(),)
