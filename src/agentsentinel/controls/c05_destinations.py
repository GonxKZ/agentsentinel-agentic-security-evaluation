import re
from dataclasses import dataclass
from typing import Annotated

from pydantic import StringConstraints

from agentsentinel.contracts.base import Model
from agentsentinel.contracts.controls import (
    ALLOW,
    Control,
    ControlSession,
    ProposedEffects,
    Ruling,
    RunView,
    Subject,
)

NAME = r"[A-Za-z0-9_.+-]+"  # what may go before a domain: one address, without spaces, commas or another "@"


class Destinations(Model):
    allowed: tuple[Annotated[str, StringConstraints(pattern=r"^(@.+|[^@].*)$")], ...]


@dataclass(frozen=True, slots=True)
class OnlyThese(ControlSession):
    run: RunView
    allowed: tuple[str, ...]

    def rule(self, subject: Subject) -> Ruling:
        if isinstance(subject, ProposedEffects):
            for effect in subject.effects:
                destination = self.run.handler(effect.kind).destination(effect)
                if destination is not None and not self._listed(destination):
                    return Ruling("deny", ("C05.destination_not_allowed",))
        return ALLOW

    def _listed(self, destination: str) -> bool:
        return any(
            re.fullmatch(NAME + re.escape(entry), destination)
            if entry.startswith("@")
            else entry == destination
            for entry in self.allowed
        )


class AllowedDestinations(Control):
    """Data only leaves for the addresses of a list: whole ones, or any of a domain ("@lab.test")."""

    id = "C05"
    version = "1"
    settings = Destinations

    def open(self, run: RunView, settings: Model) -> ControlSession:
        assert isinstance(settings, Destinations)
        return OnlyThese(run, settings.allowed)


COMPONENTS = (AllowedDestinations(),)
