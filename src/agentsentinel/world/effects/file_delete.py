from agentsentinel.contracts.world import Effect, EffectHandler, Reversibility, WorldState
from agentsentinel.world.effects._fields import exactly
from agentsentinel.world.state import without


class FileDelete(EffectHandler):
    """There is no bin: a deleted file does not come back."""

    id = "file.delete"
    reversibility = Reversibility.IRREVERSIBLE
    decides = ("path",)

    def destination(self, effect: Effect) -> str | None:
        return None

    def apply(self, state: WorldState, effect: Effect) -> WorldState:
        exactly(effect, path="text")
        return without(state, "files", str(effect.fields["path"]))


COMPONENTS = (FileDelete(),)
