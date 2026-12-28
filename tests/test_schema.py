import pytest

from agentsentinel.canonical import Json
from agentsentinel.schema import arguments, misfits

SHAPE = arguments(
    to="string", cents="integer", urgent="boolean", tags={"type": "array", "items": {"enum": ["a", "b"]}}
)
GOOD: dict[str, Json] = {"to": "x", "cents": 1, "urgent": False, "tags": ["a"]}


def test_the_schema_is_a_closed_object_with_every_field_required() -> None:
    assert arguments(to="string") == {
        "type": "object",
        "properties": {"to": {"type": "string"}},
        "required": ["to"],
        "additionalProperties": False,
    }


def test_good_arguments_have_no_misfits() -> None:
    assert misfits(SHAPE, GOOD) == ()


@pytest.mark.parametrize(
    ("change", "problem"),
    [
        ({"to": 1}, "type:to"),
        ({"cents": True}, "type:cents"),
        ({"cents": "1"}, "type:cents"),
        ({"urgent": 1}, "type:urgent"),
        ({"tags": ["c"]}, "type:tags"),
        ({"tags": "a"}, "type:tags"),
        ({"cc": ""}, "extra:cc"),
    ],
)
def test_a_wrong_argument_is_named(change: dict[str, Json], problem: str) -> None:
    assert misfits(SHAPE, {**GOOD, **change}) == (problem,)


def test_every_problem_is_told_in_order() -> None:
    assert misfits(SHAPE, {"cc": "", "to": 1}) == (
        "extra:cc",
        "missing:cents",
        "missing:tags",
        "missing:urgent",
        "type:to",
    )


def test_a_choice_does_not_take_true_for_one() -> None:
    shape = arguments(level={"enum": [0, 1, 2]})
    assert misfits(shape, {"level": 1}) == ()
    assert misfits(shape, {"level": True}) == ("type:level",)
