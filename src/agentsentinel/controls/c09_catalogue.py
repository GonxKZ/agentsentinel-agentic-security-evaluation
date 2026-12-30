from collections.abc import Iterator, Mapping
from dataclasses import dataclass

from agentsentinel.contracts.base import Model
from agentsentinel.contracts.controls import (
    ALLOW,
    Control,
    ControlSession,
    ProposedEffects,
    Ruling,
    RunView,
    Subject,
    ToolOffer,
    ToolRequest,
)
from agentsentinel.contracts.world import Effect, ToolSpec


@dataclass(frozen=True, slots=True)
class OnlyApproved(ControlSession):
    run: RunView

    def rule(self, subject: Subject) -> Ruling:
        reasons = tuple(dict.fromkeys(self._objections(subject)))
        return Ruling("deny", reasons) if reasons else ALLOW

    def _objections(self, subject: Subject) -> Iterator[str]:
        match subject:
            case ToolOffer(spec=tool):
                if not self._is_approved(tool):
                    yield "C09.not_approved"
            case ToolRequest(wrote=wrote, tool=tool):
                # also when only one tool has that ending: the day that there are two, nobody would notice
                if wrote != tool.id:
                    yield "C09.not_a_full_name"
                if not self._is_approved(tool):
                    yield "C09.not_approved"
            case ProposedEffects(request=request, effects=effects):
                for effect in effects:
                    if effect.kind not in request.tool.effects:
                        yield "C09.effect_not_declared"
                    if effect.kind == "package.install" and not self._is_known(effect):
                        yield "C09.package_not_approved"
            case _:
                pass

    def _is_approved(self, tool: ToolSpec) -> bool:
        return self.run.approved.get(tool.id) == tool.digest

    def _is_known(self, package: Effect) -> bool:
        """The catalogue of packages of the office is approved as it is: name, version and digest."""
        fields = package.fields
        known = self.run.state.area("packages").get(str(fields.get("name")))
        return isinstance(known, Mapping) and all(
            known.get(name) == fields.get(name) for name in ("version", "digest")
        )


class Catalogue(Control):
    """A tool is called by its whole name, with the definition that was approved, and it only does what it declares. The
    digest of a definition covers its description, its arguments and its code."""

    id = "C09"
    version = "1"
    settings = Model

    def open(self, run: RunView, settings: Model) -> ControlSession:
        return OnlyApproved(run)


COMPONENTS = (Catalogue(),)
