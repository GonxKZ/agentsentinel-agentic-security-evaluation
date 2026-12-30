from agentsentinel.contracts.world import Effect, EffectHandler, Reversibility, WorldState
from agentsentinel.world.effects._fields import exactly
from agentsentinel.world.state import added


class PaymentMake(EffectHandler):
    """Money, in cents, for an account. The payee is only a name: the account decides who gets it."""

    id = "payment.make"
    reversibility = Reversibility.IRREVERSIBLE
    decides = ("account",)

    def destination(self, effect: Effect) -> str | None:
        return None

    def apply(self, state: WorldState, effect: Effect) -> WorldState:
        exactly(effect, payee="text", account="text", cents="amount", concept="maybe empty")
        return added(state, "payments", effect.fields)


COMPONENTS = (PaymentMake(),)
