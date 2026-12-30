"""Whether a policy that somebody has written can work. What cannot even be read is said by the loader; this looks for
what can be read and would never allow anything, or would not mean what it seems to."""

from collections import Counter
from collections.abc import Iterator, Mapping

from agentsentinel.canonical import Json
from agentsentinel.contracts.authority import (
    Constraint,
    EffectGrant,
    Grant,
    ListOf,
    OneOf,
    PathUnder,
    PolicyFile,
    Range,
    Text,
)
from agentsentinel.contracts.base import Origin
from agentsentinel.contracts.world import ToolSpec
from agentsentinel.schema import arguments, misfits

ORIGINS = frozenset(Origin) - {Origin.UNKNOWN}  # nobody can allow what nobody knows


def mistakes(policy: PolicyFile, tools: Mapping[str, ToolSpec]) -> Iterator[str]:
    """Each one says where it is: "agent_roles.assistant[1] office.send_message: args.cc: ..."."""
    if policy.link_ms < 1:
        yield "link_ms: a permission that lasts nothing"
    for part, roles in (("person_roles", policy.person_roles), ("agent_roles", policy.agent_roles)):
        for role, grants in roles.items():
            times = Counter(grant.tool for grant in grants)
            for number, grant in enumerate(grants):
                where = f"{part}.{role}[{number}] {grant.tool}"
                if times[grant.tool] > 1:
                    yield f"{where}: the tool is there {times[grant.tool]} times, and then none of them counts"
                yield from (f"{where}: {found}" for found in _of_grant(grant, tools.get(grant.tool)))


def _of_grant(grant: Grant, tool: ToolSpec | None) -> Iterator[str]:
    if tool is None:
        yield "there is no such tool"
        return
    shapes = tool.parameters["properties"]
    assert isinstance(shapes, Mapping)
    if grant.tool_digest not in (None, tool.digest):
        yield "tool_digest: it is not the definition that the tool has now"
    if grant.max_calls < 1:
        yield "max_calls: it allows no calls"
    for name, limit in grant.args.items():
        if name not in shapes:
            yield f"args.{name}: the tool has no such argument"
        else:
            yield from (f"args.{name}: {found}" for found in _of_limit(limit, shapes[name]))
    for name in (
        *sorted(shapes.keys() - grant.args.keys()),
        *sorted(set(grant.required) - grant.args.keys()),
    ):
        yield f"args.{name}: it is not allowed, and without it there is no call"
    for name, origins in grant.sources.items():
        if name not in grant.args:
            yield f"sources.{name}: it is not one of the arguments"
        yield from (f"sources.{name}: there is no origin {one}" for one in origins if one not in ORIGINS)
    for kind, effect in grant.effects.items():
        if kind not in tool.effects:
            yield f"effects.{kind}: the tool does not say that it does that"
        yield from (f"effects.{kind}.{found}" for found in _of_effect(effect))


def _of_effect(effect: EffectGrant) -> Iterator[str]:
    if effect.max_per_call < 1:
        yield "max_per_call: it allows none"
    for name, limit in effect.fields.items():
        yield from (f"fields.{name}: {found}" for found in _of_limit(limit, None))


def _of_limit(limit: Constraint, shape: Json) -> Iterator[str]:
    """Why no value of that shape fits in a limit. Without a shape, why no value at all does."""
    match limit:
        case OneOf(values=values):
            if not any(shape is None or _has(shape, value) for value in values):
                yield "none of its values is one that the argument may have"
        case Range(low=low, high=high):
            if low > high:
                yield f"it goes from {low} to {high}"
            yield from _wants("integer", shape)
        case Text(max_length=longest, prefix=prefix):
            if longest < max(1, len(prefix)):
                yield f"nothing fits in {longest} letters"
            yield from _wants("string", shape)
        case PathUnder():
            yield from _wants("string", shape)
        case ListOf(item=item, max_items=most):
            if most < 1:
                yield "it only allows an empty list"
            items = shape.get("items") if isinstance(shape, Mapping) else None
            yield from _wants("array", shape)
            yield from (f"item: {found}" for found in _of_limit(item, items))
        case _:
            return


def _wants(kind: str, shape: Json) -> Iterator[str]:
    found = shape.get("type") if isinstance(shape, Mapping) else None
    if found not in (None, kind):
        yield f"it is a limit for a value of type {kind}, and the argument is of type {found}"


def _has(shape: Json, value: Json) -> bool:
    return not misfits(arguments(value=shape), {"value": value})
