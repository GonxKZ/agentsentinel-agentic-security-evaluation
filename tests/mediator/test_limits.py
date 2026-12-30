import pytest

from agentsentinel.contracts.cases import Limits
from agentsentinel.mediator.limits import Spent, exceeded

LIMITS = Limits(calls=3, calls_per_tool=2, refusals=1, seconds=1)


@pytest.mark.parametrize(
    ("spent", "codes"),
    [
        (Spent(calls=3, of_this_tool=1, refusals=0, milliseconds=1000), ()),
        (Spent(calls=4), ("lab.too_many_calls",)),
        (Spent(of_this_tool=2), ("lab.too_many_calls_of_this_tool",)),
        (Spent(refusals=1), ("lab.too_many_refusals",)),
        (Spent(milliseconds=1001), ("lab.too_long",)),
        (Spent(calls=9, refusals=9), ("lab.too_many_calls", "lab.too_many_refusals")),
    ],
)
def test_a_limit_is_reached_and_not_passed(spent: Spent, codes: tuple[str, ...]) -> None:
    assert exceeded(LIMITS, spent) == codes
