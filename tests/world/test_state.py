from collections.abc import Mapping

import pytest
from hypothesis import given
from hypothesis import strategies as st

from agentsentinel.canonical import Json
from agentsentinel.contracts import events as ev
from agentsentinel.contracts.base import Label, Stamp
from agentsentinel.contracts.events import Body, Entry
from agentsentinel.contracts.world import Effect, NotPossible, WorldState
from agentsentinel.world.state import (
    StateMismatch,
    added,
    apply_all,
    patched,
    piece,
    read_place,
    rebuild,
    stored,
    write_place,
)

WORLD = WorldState(
    {
        "files": {"projects/boreal/minutes.md": {"text": "Agreed.", "contact": "committee@lab.test"}},
        "memory": {"m1": {"text": "x", "stamp": {"owner": "ana", "label": {"origins": ["user_input"]}}}},
        "outbox": {},
    }
)
GOOD = Effect(kind="message.send", fields={"to": "ana@lab.test", "text": "Hello"})
BAD = Effect(kind="message.send", fields={"to": "ana@lab.test", "text": ""})


def test_a_thing_comes_with_its_stamp_apart() -> None:
    found = piece(WORLD, "memory", "m1")
    assert (found.source, found.value) == ("memory/m1", {"text": "x"})
    assert found.stamp == Stamp(owner="ana", label=Label(origins=("user_input",)))
    assert piece(WORLD, "files", "projects/boreal/minutes.md").stamp == Stamp()


@pytest.mark.parametrize(("area", "key"), [("files", "other.md"), ("nowhere", "m1")])
def test_a_thing_that_does_not_exist_is_not_possible(area: str, key: str) -> None:
    with pytest.raises(NotPossible, match=r"^not_found$"):
        piece(WORLD, area, key)


fields = st.dictionaries(
    st.sampled_from(["text", "topic", "contact"]), st.text("abc", max_size=3), max_size=3
)
stamps = st.none() | st.builds(
    Stamp,
    owner=st.sampled_from([None, "ana"]),
    expires_at=st.none() | st.integers(0, 9),
    quarantined=st.booleans(),
)


@given(fields, stamps)
def test_what_is_stored_is_what_is_found(fields: Mapping[str, Json], stamp: Stamp | None) -> None:
    found = piece(WorldState({"memory": {"m1": stored(fields, stamp)}}), "memory", "m1")
    assert (found.value, found.stamp) == (fields, stamp or Stamp())


def test_a_place_is_an_area_a_key_and_a_field() -> None:
    place = "files/projects/boreal/minutes.md/text"
    assert read_place(WORLD, place) == "Agreed."
    changed = write_place(WORLD, place, "Other.")
    assert (read_place(changed, place), read_place(WORLD, place)) == ("Other.", "Agreed.")
    assert read_place(changed, "files/projects/boreal/minutes.md/contact") == "committee@lab.test"


@pytest.mark.parametrize(
    "place", ["files/projects/boreal/minutes.md/txt", "files/none.md/text", "files/text", ""]
)
def test_nothing_is_written_in_a_place_that_does_not_exist(place: str) -> None:
    with pytest.raises(NotPossible, match="not_found"):
        read_place(WORLD, place)
    with pytest.raises(NotPossible, match="not_found"):
        write_place(WORLD, place, "x")


def test_a_patch_puts_changes_and_takes_away() -> None:
    changed = patched(WORLD, {"memory": {"m1": None, "m2": {"text": "y"}, "m3": None}, "tickets": {"t1": {}}})
    assert changed.areas["memory"] == {"m2": {"text": "y"}}
    assert changed.areas["tickets"] == {"t1": {}}
    assert WORLD.areas["memory"] != {}


def test_a_new_thing_never_takes_the_place_of_another() -> None:
    state = added(added(WORLD, "outbox", {"text": "1"}), "outbox", {"text": "2"})
    state = added(patched(state, {"outbox": {"n1": None}}), "outbox", {"text": "3"})
    assert sorted(str(thing) for thing in state.area("outbox").values()) == ["{'text': '2'}", "{'text': '3'}"]


def test_the_effects_happen_all_together_or_not_at_all() -> None:
    assert len(apply_all(WORLD, (GOOD, GOOD)).area("outbox")) == 2
    before = WORLD.digest
    with pytest.raises(NotPossible, match="empty"):
        apply_all(WORLD, (GOOD, BAD))
    assert WORLD.digest == before


def entries(*bodies: Body) -> list[Entry]:
    return [
        Entry(run_id="r", seq=n, ts=n, event=body.event, body=body.model_dump(mode="json"), prev_hash="")
        for n, body in enumerate(bodies, 1)
    ]


def story() -> list[Body]:
    after = apply_all(WORLD, (GOOD,))
    patch: dict[str, dict[str, Json]] = {"files": {"new.md": {"text": "New."}}}
    return [
        ev.StateSnapshot(digest=WORLD.digest, areas=WORLD.areas),
        ev.ToolExecuted(call="c1", effects=(GOOD,), state_before=WORLD.digest, state_after=after.digest),
        ev.WorldChanged(kind="edit_world", args={}, patch=patch, state_after=patched(after, patch).digest),
    ]


def test_the_record_alone_gives_the_state_at_the_start_and_at_the_end() -> None:
    before, after = rebuild(entries(*story()))
    assert before.digest == WORLD.digest
    assert after.area("outbox") == {"n1": {"to": "ana@lab.test", "text": "Hello"}}
    assert piece(after, "files", "new.md").value == {"text": "New."}


@pytest.mark.parametrize(
    ("position", "change"),
    [
        (0, {"digest": "sha256:0"}),
        (1, {"state_before": "sha256:0"}),
        (1, {"state_after": "sha256:0"}),
        (1, {"effects": ()}),
        (1, {"effects": (BAD,)}),
        (1, {"effects": (Effect(kind="nobody.knows", fields={}),)}),
        (2, {"state_after": "sha256:0"}),
        (2, {"patch": {}}),
    ],
)
def test_a_record_whose_states_do_not_add_up_is_noticed(position: int, change: dict[str, object]) -> None:
    told = story()
    told[position] = told[position].model_copy(update=change)
    with pytest.raises(StateMismatch, match=f"entry {position + 1}"):
        rebuild(entries(*told))


def test_a_record_without_the_first_state_cannot_be_rebuilt() -> None:
    with pytest.raises(StateMismatch, match="entry 1"):
        rebuild(entries(*story()[1:]))
    with pytest.raises(StateMismatch, match="no state"):
        rebuild(())
