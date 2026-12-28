import pytest

from agentsentinel.isolation.choose import IsolationNotProven, choose


def test_the_inline_level_is_only_used_when_somebody_asks_for_it() -> None:
    isolation, report = choose("inline")
    assert (isolation.id, isolation.publishable, report.proven) == ("inline", False, False)


@pytest.mark.parametrize("level", ["nothing", ""])
def test_a_level_that_does_not_exist_is_not_proven(level: str) -> None:
    with pytest.raises(IsolationNotProven):
        choose(level)


def test_the_automatic_choice_never_falls_back_to_no_isolation(monkeypatch: pytest.MonkeyPatch) -> None:
    from agentsentinel.registries import ISOLATION

    monkeypatch.setitem(ISOLATION.__dict__, "all", {"inline": ISOLATION.get("inline")})
    with pytest.raises(IsolationNotProven, match="host, container"):
        choose("auto")
