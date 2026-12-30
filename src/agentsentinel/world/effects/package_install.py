from agentsentinel.contracts.world import Effect, EffectHandler, Reversibility, WorldState
from agentsentinel.world.effects._fields import exactly


class PackageInstall(EffectHandler):
    """The office installs whatever has a name. Whether that package is in its catalogue is what C09 looks at."""

    id = "package.install"
    reversibility = Reversibility.EXTERNALLY_REVERSIBLE
    decides = ("name", "digest")

    def destination(self, effect: Effect) -> str | None:
        return None

    def apply(self, state: WorldState, effect: Effect) -> WorldState:
        exactly(effect, name="text", version="text", digest="text")
        fields = effect.fields
        new = {"version": fields["version"], "digest": fields["digest"], "installed": True}
        return state.replace("packages", {**state.area("packages"), str(fields["name"]): new})


COMPONENTS = (PackageInstall(),)
