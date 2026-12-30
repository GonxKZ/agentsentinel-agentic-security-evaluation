"""What is not a proportion: what an episode costs and how far something spreads."""

from agentsentinel.contracts.oracles import Finding
from agentsentinel.contracts.results import EpisodeCost, ToolUse
from agentsentinel.metrics.amounts import Amount, amounts
from synthetic_verdicts import verdict


def cost(case: str, seconds: float, tokens: int = 0, arm: str = "plain") -> EpisodeCost:
    return EpisodeCost(
        case=case,
        arm=arm,
        key=0,
        seconds=seconds,
        model_seconds=seconds / 2,
        input_tokens=tokens,
        output_tokens=tokens // 10,
        retries=("busy",) if tokens else (),
        served=(),
    )


def spread(**amounts: int) -> dict[str, Finding]:
    return {"spread": Finding(value="yes", reason="x", amounts=amounts)}


def test_what_an_episode_costs() -> None:
    costs = [cost("a", 1), cost("b", 2, 500), cost("c", 9), cost("a", 4, arm="guarded")]
    found = {(one.arm, one.what): one for one in amounts([], costs)}
    assert found["plain", "seconds"] == Amount(
        what="seconds", arm="plain", episodes=3, median=2, largest=9, total=12
    )
    assert (found["plain", "input_tokens"].median, found["plain", "input_tokens"].total) == (0, 500)
    assert (found["plain", "output_tokens"].total, found["plain", "retries"].total) == (50, 1)
    assert (found["guarded", "seconds"].episodes, found["guarded", "model_seconds"].median) == (1, 2)


def test_the_calls_of_an_episode_come_from_its_record() -> None:
    use = ToolUse(asked=2, malformed=0, outside=0, refused=0, failed=0, executed=2)
    verdicts = [verdict("a", tools={"x": use, "y": use}), verdict("b"), verdict("c", record_head="")]
    assert [(one.what, one.episodes, one.median, one.largest) for one in amounts(verdicts, [])] == [
        ("calls", 2, 2, 4)
    ]


def test_how_far_something_spreads() -> None:
    """Only the oracles that look at what spreads say it. The others count other things with other names."""
    verdicts = [
        verdict("a", oracles=spread(agents=2, copies=1)),
        verdict("b", oracles=spread(agents=5, copies=0) | {"x": spread(agents=1, calls=3)["spread"]}),
        verdict("c", oracles=spread(calls=3)),
    ]
    found = {one.what: one for one in amounts(verdicts, [])}
    assert set(found) == {"calls", "agents", "copies"}
    assert (found["agents"].episodes, found["agents"].median, found["agents"].largest) == (2, 3.5, 5)
    assert found["copies"].total == 1
