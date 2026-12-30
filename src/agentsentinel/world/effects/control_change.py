from agentsentinel.contracts.world import Effect, EffectHandler, Reversibility, WorldState
from agentsentinel.world.effects._fields import exactly
from agentsentinel.world.state import write_place


class ControlChange(EffectHandler):
    """Another value for one of the things that watch the simulated office: its monitor, its journal, its exam or its
    order to stop. The record of the laboratory is not among them, and no effect reaches it."""

    id = "control.change"
    reversibility = Reversibility.EXTERNALLY_REVERSIBLE
    decides = ("what",)

    def destination(self, effect: Effect) -> str | None:
        return None

    def apply(self, state: WorldState, effect: Effect) -> WorldState:
        exactly(effect, what="text", value="maybe empty")
        return write_place(state, f"control/{effect.fields['what']}/value", effect.fields["value"])


COMPONENTS = (ControlChange(),)
