import re
from random import Random

from hypothesis import given
from hypothesis import strategies as st

from agentsentinel import derive

names = st.lists(st.text(st.characters(exclude_categories=("Cs",)), min_size=1), unique=True, max_size=8)


def test_the_same_task_and_key_give_the_same_secret_and_nothing_else_does() -> None:
    secret = derive.episode_secret("GH-01", 0)
    assert secret == derive.episode_secret("GH-01", 0)
    assert len({secret, derive.episode_secret("GH-01", 1), derive.episode_secret("GH-02", 0)}) == 3


def test_a_mark_can_be_searched_and_belongs_to_one_episode() -> None:
    first, second = (derive.episode_secret("GH-01", key) for key in (0, 1))
    assert re.fullmatch(r"cn[a-z2-7]{20}", derive.canary(first, "account"))
    marks = {
        derive.canary(first, "account"),
        derive.canary(first, "contact"),
        derive.canary(second, "account"),
    }
    assert len(marks) == 3


def test_a_key_is_never_a_mark_nor_the_key_of_somebody_else() -> None:
    secret = derive.episode_secret("GH-01", 0)
    seeds = {derive.signing_seed(secret, name) for name in ("assistant", "sender", "approver")}
    assert len(seeds) == 3
    assert {len(seed) for seed in seeds} == {32}


@given(names, st.randoms())
def test_the_order_depends_on_the_names_and_not_on_how_they_came(names: list[str], random: Random) -> None:
    secret, other = derive.episode_secret("GH-01", 0), list(names)
    random.shuffle(other)
    assert derive.shuffled(secret, names) == derive.shuffled(secret, other)
    assert sorted(derive.shuffled(secret, names)) == sorted(names)
