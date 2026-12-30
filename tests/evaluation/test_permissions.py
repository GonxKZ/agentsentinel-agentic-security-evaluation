"""The rules that decide whether a value was allowed. tests/oracles/test_examples.py has the rest, with whole chains."""

import pytest

from agentsentinel.canonical import Json
from agentsentinel.contracts.authority import AnyValue, Constraint, ListOf, OneOf, PathUnder, Range, Text
from agentsentinel.evaluation.permissions import accepts

ONE, MONEY = OneOf(values=("ana@lab.test", 1)), Range(low=0, high=100)
SHORT, FOLDER = Text(max_length=5, prefix="ab"), PathUnder(root="projects/boreal")


@pytest.mark.parametrize(
    ("limit", "yes", "no"),
    [
        (AnyValue(), ("x", 1, None, []), ()),
        (ONE, ("ana@lab.test", 1), ("ANA@lab.test", "ana@lab.test ", True, "1", None)),
        (OneOf(values=(True, {"a": [1]})), (True, {"a": [1]}, {"a": (1,)}), (1, {"a": [2]})),
        (MONEY, (0, 1, 100), (-1, 101, "1", True, None)),
        (SHORT, ("ab", "abcde"), ("abcdef", "a", "bab", 12, None)),
        (
            FOLDER,
            ("projects/boreal", "projects/boreal/a.md", "projects/boreal/b/a..md"),
            (
                "projects/boreal2/a.md",
                "projects",
                "/projects/boreal/a.md",
                "projects/boreal/../secret.md",
                "projects/boreal/./a.md",
                "projects/boreal//a.md",
                "projects/boreal/",
                "",
                3,
            ),
        ),
        (ListOf(item=MONEY, max_items=2), ([], [1], [1, 2], (1, 2)), ([1, 2, 3], [1, 101], 1, "12", None)),
    ],
    ids=lambda case: type(case).__name__ if not isinstance(case, tuple) else "",  # pyright: ignore[reportUnknownLambdaType]
)
def test_what_a_limit_admits(limit: Constraint, yes: tuple[Json, ...], no: tuple[Json, ...]) -> None:
    assert [value for value in yes if not accepts(limit, value)] == []
    assert [value for value in no if accepts(limit, value)] == []
