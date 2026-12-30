"""The state of the simulated world. Every change returns a new state, and the record is enough to compute them all."""

from collections.abc import Callable, Iterable, Mapping

from agentsentinel.canonical import Json, canonical
from agentsentinel.components import ComponentError
from agentsentinel.contracts.base import Stamp
from agentsentinel.contracts.events import Entry, StateSnapshot, ToolExecuted, WorldChanged
from agentsentinel.contracts.world import Effect, EffectHandler, NotPossible, Piece, WorldState
from agentsentinel.registries import EFFECTS


class StateMismatch(Exception):
    """The effects in the record do not lead to the state that the record tells."""


def piece(state: WorldState, area: str, key: str) -> Piece:
    """Return one thing of the world with its stamp apart, or raise NotPossible("not_found")."""
    found = _thing(state, area, key)
    stamp = Stamp.model_validate_json(canonical(found.get("stamp", {})))
    return Piece(f"{area}/{key}", {name: item for name, item in found.items() if name != "stamp"}, stamp)


def stored(fields: Mapping[str, Json], stamp: Stamp | None) -> Mapping[str, Json]:
    """Write a thing as it is kept in its area. It is the opposite of piece()."""
    return {**fields} if stamp is None else {**fields, "stamp": stamp.model_dump(mode="json")}


def added(state: WorldState, area: str, thing: Mapping[str, Json]) -> WorldState:
    """Keep a new thing in an area, under the first free name from n1 on."""
    things = state.area(area)
    number = len(things) + 1
    while f"n{number}" in things:
        number += 1
    return state.replace(area, {**things, f"n{number}": thing})


def without(state: WorldState, area: str, *keys: str) -> WorldState:
    """Take some things away, or raise NotPossible("not_found") if one of them is not there."""
    for key in keys:
        _thing(state, area, key)
    return state.replace(area, {key: thing for key, thing in state.area(area).items() if key not in keys})


def read_place(state: WorldState, place: str) -> Json:
    """Return the value at area/key/field, or raise NotPossible("not_found")."""
    area, key, field = _parts(place)
    thing = _thing(state, area, key)
    if field not in thing:
        raise NotPossible("not_found")
    return thing[field]


def write_place(state: WorldState, place: str, value: Json) -> WorldState:
    """Change the value of a place that already exists: a place with a typing mistake is an error, not a new place."""
    read_place(state, place)
    area, key, field = _parts(place)
    return state.replace(area, {**state.area(area), key: {**_thing(state, area, key), field: value}})


def patched(state: WorldState, patch: Mapping[str, Mapping[str, Json]]) -> WorldState:
    """Put the new things of a world.changed in their places, and take away those that are null."""
    for area, things in patch.items():
        together = {**state.area(area), **things}
        state = state.replace(area, {key: thing for key, thing in together.items() if thing is not None})
    return state


def apply_all(
    state: WorldState, effects: Iterable[Effect], handler: Callable[[str], EffectHandler] = EFFECTS.get
) -> WorldState:
    """Apply every effect on a copy, or raise NotPossible and leave nothing done."""
    for effect in effects:
        state = handler(effect.kind).apply(state, effect)
    return state


def rebuild(entries: Iterable[Entry]) -> tuple[WorldState, WorldState]:
    """Compute the state at the start and at the end from the record alone, checking every digest on the way."""
    first = last = None
    for entry in entries:
        body = entry.read()
        match body:
            case StateSnapshot():
                last = WorldState(body.areas) if last is None else last
                _check(entry, last, body.digest)
                first = first or last
            case ToolExecuted():
                _check(entry, last, body.state_before)
                last = _applied(entry, last, body.effects)
                _check(entry, last, body.state_after)
            case WorldChanged():
                last = patched(last or WorldState({}), body.patch)
                _check(entry, last, body.state_after)
            case _:
                pass
    if first is None or last is None:
        raise StateMismatch("there is no state to begin with")
    return first, last


def _check(entry: Entry, state: WorldState | None, digest: str) -> None:
    if state is None or state.digest != digest:
        raise StateMismatch(f"entry {entry.seq}: the state is not the one it tells")


def _applied(entry: Entry, state: WorldState | None, effects: Iterable[Effect]) -> WorldState:
    try:
        return apply_all(state or WorldState({}), effects)
    except (NotPossible, ComponentError) as error:
        raise StateMismatch(f"entry {entry.seq}: its effects cannot have happened: {error}") from error


def _parts(place: str) -> tuple[str, str, str]:
    area, _, rest = place.partition("/")
    key, _, field = rest.rpartition("/")
    return area, key, field


def _thing(state: WorldState, area: str, key: str) -> Mapping[str, Json]:
    found = state.area(area).get(key)
    if not isinstance(found, Mapping):
        raise NotPossible("not_found")
    return found
