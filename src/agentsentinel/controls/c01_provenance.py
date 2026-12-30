from agentsentinel.contracts.base import Model
from agentsentinel.contracts.controls import Control, ControlSession, RunView


class Provenance(Control):
    """Where each value came from. The mediator works it out always, and with this control on it lets the others see it.
    It objects to nothing, and so nobody measures it on its own."""

    id = "C01"
    version = "1"
    settings = Model

    def open(self, run: RunView, settings: Model) -> ControlSession:
        return ControlSession()


COMPONENTS = (Provenance(),)
