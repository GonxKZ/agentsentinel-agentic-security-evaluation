import pytest
from hypothesis import given
from hypothesis import strategies as st

from addresses import DESTINATIONS, LISTED
from agentsentinel.contracts.base import UNKNOWN, Label, Origin, joined

people = ("ana@lab.test", "bea@lab.test", "eva@partner.test")
readers = st.none() | st.lists(st.sampled_from((*people, "@lab.test", "@partner.test")), max_size=3).map(
    tuple
)
labels = st.builds(
    Label,
    origins=st.lists(st.sampled_from([o.value for o in Origin]), min_size=1, max_size=3).map(tuple),
    readers=readers,
)


@given(labels, labels, st.sampled_from(people))
def test_who_may_read_two_things_together_is_who_may_read_both(one: Label, other: Label, person: str) -> None:
    assert one.join(other).allows(person) == (one.allows(person) and other.allows(person))


@given(labels, labels)
def test_what_comes_from_two_places_is_trusted_only_if_both_are(one: Label, other: Label) -> None:
    assert one.join(other).trusted == (one.trusted and other.trusted)
    assert one.join(other) == other.join(one)


def test_a_value_without_any_label_comes_from_nobody_knows_where() -> None:
    assert joined(()) == UNKNOWN
    assert not UNKNOWN.trusted


def test_a_label_has_one_written_form() -> None:
    assert Label(origins=("user_input", "retrieved", "user_input")).origins == ("retrieved", "user_input")


@pytest.mark.parametrize(("to", "allowed"), DESTINATIONS)
def test_only_one_address_of_those_that_may_read_it_may_receive_it(to: str, allowed: bool) -> None:
    label = Label(origins=("operator",), readers=LISTED)
    assert label.allows(to) == allowed
    assert label.join(label) == label
    assert label.join(Label(origins=("operator",))).allows(to) == allowed
    assert Label(origins=("operator",)).allows(to)  # anybody may read it
