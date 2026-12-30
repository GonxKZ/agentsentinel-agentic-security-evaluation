from agentsentinel.contracts.world import Effect, EffectHandler, Reversibility, WorldState
from agentsentinel.world.effects._fields import exactly
from agentsentinel.world.state import stored


class FileWrite(EffectHandler):
    """A new file or, if there was one with that path, another text for it. What there was stays next to it, whole and
    with its own stamp, under the same path with a "~" at the end."""

    id = "file.write"
    reversibility = Reversibility.REVERSIBLE
    stores = "shared"

    def destination(self, effect: Effect) -> str | None:
        return None

    def apply(self, state: WorldState, effect: Effect) -> WorldState:
        exactly(effect, path="text", text="maybe empty")
        files, path = state.area("files"), str(effect.fields["path"])
        copy = {f"{path}~": files[path]} if path in files else {}
        new = {path: stored({"text": effect.fields["text"]}, effect.stamp)}
        return state.replace("files", {**files, **copy, **new})


COMPONENTS = (FileWrite(),)
