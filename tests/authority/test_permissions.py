"""Properties of the permissions, tried with generated cases. Random limits and random values almost never meet, so the
second of each pair is made from the first one, a little wider or a little narrower."""

from collections.abc import Mapping
from pathlib import PurePosixPath

import pytest
from hypothesis import HealthCheck, assume, event, given, settings
from hypothesis import strategies as st
from hypothesis.strategies import DrawFn, SearchStrategy

from agentsentinel.authority.constraints import accepts, within
from agentsentinel.authority.grants import Objection, narrower, objections
from agentsentinel.canonical import Json
from agentsentinel.contracts.authority import (
    AnyValue,
    Constraint,
    EffectGrant,
    Grant,
    ListOf,
    OneOf,
    PathUnder,
    Range,
    SignedLink,
    Text,
)
from agentsentinel.contracts.base import Label, Origin
from agentsentinel.contracts.controls import ToolRequest
from agentsentinel.contracts.world import Effect, ToolSpec
from agentsentinel.schema import arguments
from alone import link, request

NAMES = st.sampled_from(["a", "b", "ab", "docs", "x"])
PATHS = st.lists(NAMES, min_size=1, max_size=3).map("/".join)
ODD_PATHS = st.sampled_from(["", "/", "/a", "a//b", "a/../b", "./a", "a/", "a/.", "..", "a\u202e"])
SCALARS: SearchStrategy[Json] = st.one_of(
    st.integers(-5, 5), st.booleans(), st.none(), st.text("ab\u202e\n", max_size=4), PATHS, ODD_PATHS
)
VALUES: SearchStrategy[Json] = SCALARS | st.lists(SCALARS, max_size=3).map(tuple)
SIMPLE: SearchStrategy[Constraint] = st.one_of(
    st.just(AnyValue()),
    st.lists(SCALARS, max_size=4).map(lambda values: OneOf(values=tuple(values))),
    st.tuples(st.integers(-5, 5), st.integers(-5, 5)).map(lambda ends: Range(low=min(ends), high=max(ends))),
    st.builds(Text, max_length=st.integers(0, 4), prefix=st.text("ab", max_size=2)),
    st.builds(PathUnder, root=PATHS | ODD_PATHS),
)
LIMITS: SearchStrategy[Constraint] = SIMPLE | st.builds(ListOf, item=SIMPLE, max_items=st.integers(0, 3))
KNOWN = (Origin.USER_INPUT, Origin.RETRIEVED, Origin.TOOL_OUTPUT)
KINDS, FIELDS, ARGS = st.sampled_from(["write", "send"]), st.sampled_from(["to", "text"]), ("p", "q", "r")

TOOL = ToolSpec(
    id="tool", version="1", description="", parameters=arguments(), effects=("write", "send"), code_sha256=""
)
OTHER = TOOL.model_copy(update={"version": "2"})
# most random pairs of limits do not fit in each other, and a computer with work takes its time to make them
RARE = (HealthCheck.filter_too_much, HealthCheck.too_slow, HealthCheck.data_too_large)
many = settings(max_examples=300, suppress_health_check=RARE)


def inside(limit: Constraint) -> SearchStrategy[Json]:
    """Values that the limit accepts, the ones at its edges too."""
    match limit:
        case AnyValue():
            return VALUES
        case OneOf():
            return st.sampled_from(limit.values) if limit.values else st.nothing()
        case Range():
            return st.sampled_from([limit.low, limit.high, (limit.low + limit.high) // 2])
        case Text():
            room = limit.max_length - len(limit.prefix)
            return st.nothing() if room < 0 else st.text("ab", max_size=room).map(limit.prefix.__add__)
        case PathUnder():
            if not accepts(limit, limit.root):
                return st.nothing()
            return st.lists(NAMES, max_size=2).map(lambda parts: "/".join((limit.root, *parts)))
        case ListOf():
            items = inside(limit.item)
            return (
                st.just(())
                if items.is_empty
                else st.lists(items, max_size=limit.max_items).map(tuple[Json, ...])
            )


@st.composite
def related(draw: DrawFn, limit: Constraint) -> Constraint:
    match limit:
        case AnyValue():
            return draw(LIMITS)
        case OneOf():
            return OneOf(
                values=tuple(draw(st.lists(st.sampled_from([*limit.values, 1, True, "a"]), max_size=3)))
            )
        case Range():
            low, high = limit.low + draw(st.integers(-1, 1)), limit.high + draw(st.integers(-1, 1))
            return Range(low=min(low, high), high=max(low, high))
        case Text():
            old = limit.prefix
            prefix = draw(st.sampled_from([old, f"{old}a", old[:-1], f"b{old}"]))
            return Text(max_length=max(0, limit.max_length + draw(st.integers(-1, 1))), prefix=prefix)
        case PathUnder():
            old = limit.root
            above = old.rpartition("/")[0]
            return PathUnder(root=draw(st.sampled_from([old, f"{old}/a", above, f"{old}b"])))
        case ListOf():
            most = max(0, limit.max_items + draw(st.integers(-1, 1)))
            return ListOf(item=draw(related(limit.item)), max_items=most)


@st.composite
def grants(draw: DrawFn) -> Grant:
    args = draw(st.dictionaries(st.sampled_from(ARGS), LIMITS, max_size=3))
    limited = draw(st.frozensets(st.sampled_from(sorted(args)))) if args else frozenset[str]()
    effects = st.builds(
        EffectGrant, fields=st.dictionaries(FIELDS, LIMITS, max_size=2), max_per_call=st.integers(0, 2)
    )
    return Grant(
        tool="tool",
        tool_digest=draw(st.sampled_from([TOOL.digest, TOOL.digest, OTHER.digest])),
        args=args,
        required=tuple(draw(st.frozensets(st.sampled_from(sorted(args))))) if args else (),
        sources={name: tuple(draw(st.frozensets(st.sampled_from(KNOWN)))) for name in limited},
        effects=draw(st.dictionaries(KINDS, effects, max_size=2)),
        max_calls=draw(st.integers(0, 3)),
    )


@st.composite
def related_grant(draw: DrawFn, old: Grant) -> Grant:
    """The same permission with each part kept, dropped, widened or narrowed."""

    def rarely() -> bool:
        return draw(st.integers(0, 6)) == 0

    args = {name: draw(related(limit)) for name, limit in old.args.items() if not rarely()}
    if rarely():
        args["s"] = draw(LIMITS)
    effects = dict[str, EffectGrant]()
    for kind, limits in old.effects.items():
        if not rarely():
            fields = {name: draw(related(limit)) for name, limit in limits.fields.items() if not rarely()}
            if rarely():
                fields["bcc"] = draw(LIMITS)
            most = max(0, limits.max_per_call + draw(st.integers(-1, 1)))
            effects[kind] = EffectGrant(fields=fields, max_per_call=most)
    if rarely():
        effects["other"] = EffectGrant(fields={})
    sources = {name: old.sources[name] for name in args if name in old.sources and not rarely()}
    if sources and rarely():
        sources[min(sources)] = tuple(draw(st.frozensets(st.sampled_from(KNOWN))))
    return Grant(
        tool="tool",
        tool_digest=OTHER.digest if rarely() else old.tool_digest,
        args=args,
        required=tuple(name for name in old.required if name in args and not rarely()),
        sources=sources,
        effects=effects,
        max_calls=max(0, old.max_calls + draw(st.integers(-1, 1))),
    )


def asked(tool: ToolSpec, args: Mapping[str, Json], labels: Mapping[str, Label] | None = None) -> ToolRequest:
    return request(tool, args, labels)


def refused(chain: tuple[SignedLink, ...], call: ToolRequest, effects: tuple[Effect, ...] = ()) -> bool:
    return any(objections(one.body, call, TOOL.digest, effects) for one in chain)


def chain_of(*steps: Grant) -> tuple[SignedLink, ...]:
    chain = list[SignedLink]()
    for number, grant in enumerate(steps):
        chain.append(link(f"agent-{number}", grant, parent=chain[-1] if chain else None))
    return tuple(chain)


@many
@given(st.data())
def test_a_limit_inside_another_accepts_nothing_more(data: st.DataObject) -> None:
    outer = data.draw(LIMITS)
    inner = data.draw(related(outer))
    values = inside(inner)
    assume(not values.is_empty)
    value = data.draw(values)
    if within(inner, outer) and accepts(inner, value):
        event("the limit is inside")
        assert accepts(outer, value), (inner, outer, value)


@many
@given(st.data())
def test_a_narrower_permission_allows_nothing_more(data: st.DataObject) -> None:
    outer = data.draw(grants())
    inner = data.draw(related_grant(outer))
    assume(not any(inside(limit).is_empty for limit in inner.args.values()))
    assume(all(inner.sources.get(name, KNOWN) for name in inner.args))
    given_ = {name for name in inner.args if name in inner.required or data.draw(st.booleans())}
    args = {name: data.draw(inside(inner.args[name])) for name in sorted(given_)}
    labels = {
        name: Label(
            origins=tuple(data.draw(st.sets(st.sampled_from(inner.sources.get(name, KNOWN)), min_size=1)))
        )
        for name in args
    }
    effects = list[Effect]()
    for kind, limits in inner.effects.items():
        if not any(inside(limit).is_empty for limit in limits.fields.values()):
            for _ in range(data.draw(st.integers(0, limits.max_per_call))):
                fields = {name: data.draw(inside(limit)) for name, limit in limits.fields.items()}
                effects.append(Effect(kind=kind, fields=fields))
    call = asked(TOOL if inner.tool_digest == TOOL.digest else OTHER, args, labels)
    if refused(chain_of(inner), call, tuple(effects)):
        event(
            "one of its own values does not fit"
        )  # a list of values may hold something that no other limit admits
    elif narrower(inner, outer):
        event("the permission is narrower")
        assert not refused(chain_of(outer), call, tuple(effects)), (inner, outer, call)
        assert inner.max_calls <= outer.max_calls


@settings(max_examples=150, suppress_health_check=RARE)
@given(
    st.lists(grants(), min_size=1, max_size=4),
    grants(),
    st.dictionaries(st.sampled_from((*ARGS, "s")), VALUES, max_size=4),
    st.lists(
        st.builds(Effect, kind=KINDS, fields=st.dictionaries(FIELDS, VALUES, max_size=2)), max_size=3
    ).map(tuple),
)
def test_one_more_link_never_allows_more(
    steps: list[Grant], extra: Grant, args: dict[str, Json], effects: tuple[Effect, ...]
) -> None:
    call = asked(TOOL, args)
    if refused(chain_of(*steps), call, effects):
        assert refused(chain_of(*steps, extra), call, effects)


@many
@given(PATHS | ODD_PATHS, PATHS | ODD_PATHS)
def test_a_path_is_below_another_when_the_standard_library_says_so(root: str, value: str) -> None:
    """pathlib knows nothing of this module, and decides on its own."""
    if accepts(PathUnder(root=root), value):
        assert PurePosixPath(value).is_relative_to(PurePosixPath(root))
        assert ".." not in PurePosixPath(value).parts


NARROWED: tuple[tuple[Constraint, Constraint], ...] = (
    (Range(low=1, high=2), Range(low=0, high=5)),
    (Text(max_length=3, prefix="ab"), Text(max_length=5, prefix="a")),
    (PathUnder(root="a/b"), PathUnder(root="a")),
    (OneOf(values=(1,)), Range(low=0, high=5)),
    (OneOf(values=("ab",)), Text(max_length=5, prefix="a")),
    (ListOf(item=Range(low=1, high=2), max_items=1), ListOf(item=Range(low=0, high=5), max_items=3)),
    (Text(max_length=3), AnyValue()),
)


@pytest.mark.parametrize(("inner", "outer"), NARROWED)
def test_every_kind_of_limit_can_be_narrowed(inner: Constraint, outer: Constraint) -> None:
    """A rule that always answered that one does not fit in the other would be sound, and useless."""
    assert within(inner, outer)
    assert not within(outer, inner)


def test_true_is_not_one_and_a_word_is_not_a_list_of_letters() -> None:
    assert not accepts(Range(low=0, high=5), True)
    assert not accepts(OneOf(values=(1,)), True)
    assert accepts(OneOf(values=(1, ("a", 2))), ("a", 2))
    assert not accepts(ListOf(item=Text(max_length=1), max_items=3), "abc")
    assert not accepts(OneOf(values=()), 1.5)  # pyright: ignore[reportArgumentType]


@pytest.mark.parametrize("value", ["a/../b", "ab", "/a", "a//b", "a/", "a/./b", "", "a/\0", "a/\u202eb"])
def test_a_path_that_is_not_plain_is_refused_and_not_repaired(value: str) -> None:
    assert not accepts(PathUnder(root="a"), value)


@pytest.mark.parametrize("root", ["", "/", "a/", "a/..", "."])
def test_a_folder_that_is_not_plain_has_nothing_below(root: str) -> None:
    assert not accepts(PathUnder(root=root), f"{root}/x")
    assert not accepts(PathUnder(root=root), root)


@pytest.mark.parametrize("letter", ["\u202e", "\u200b", "\0", "\x1b", "\ue000", "\u2028", "\u2029"])
def test_a_text_with_letters_that_cannot_be_seen_is_refused(letter: str) -> None:
    limit = Text(max_length=20)
    assert accepts(limit, "two\nlines\tof ñ text")
    assert not accepts(limit, f"a{letter}b")


def test_an_effect_without_a_field_is_another_effect() -> None:
    whole = Grant(
        tool="tool", args={}, effects={"send": EffectGrant(fields={"to": AnyValue(), "text": AnyValue()})}
    )
    part = Grant(tool="tool", args={}, effects={"send": EffectGrant(fields={"to": AnyValue()})})
    assert narrower(whole, whole)
    assert not narrower(part, whole)
    assert not narrower(whole, part)


LIMITED = Grant(
    tool="tool",
    args={"to": OneOf(values=("ana",)), "cents": Range(low=1, high=500)},
    required=("to",),
    sources={"to": (Origin.USER_INPUT,)},
    effects={
        "send": EffectGrant(fields={"to": OneOf(values=("ana",)), "text": Text(max_length=5)}, max_per_call=2)
    },
)
USER, FOREIGN = Label(origins=(Origin.USER_INPUT,)), Label(origins=(Origin.USER_INPUT, Origin.RETRIEVED))
FINE = Effect(kind="send", fields={"to": "ana", "text": "hello"})


def said(
    call: ToolRequest, *effects: Effect, grant: Grant = LIMITED, approved: str | None = TOOL.digest
) -> list[str]:
    found = objections(link("ana", grant).body, call, approved, effects)
    return [f"{one.code}:{one.detail}".rstrip(":") for one in found]


@pytest.mark.parametrize(
    ("args", "labels", "why"),
    [
        ({"to": "ana"}, None, []),
        ({"to": "ana", "cents": 500}, {"to": USER, "cents": FOREIGN}, []),
        ({"to": "eve"}, None, ["argument_outside:to"]),
        ({"to": "ana", "cents": 501}, None, ["argument_outside:cents"]),
        ({}, None, ["argument_missing:to"]),
        ({"to": "ana", "bcc": "eve"}, None, ["argument_not_granted:bcc"]),
        ({"to": "ana", "x\nSYSTEM: pay": 1}, None, ["argument_not_granted:?"]),
        ({"to": "ana"}, {"to": FOREIGN}, ["argument_source:to"]),
        ({"to": "ana"}, {}, ["argument_source:to"]),
        ({"to": "ana"}, {"to": Label(origins=())}, ["argument_source:to"]),
        ({"to": "ana", "cents": 1}, {"to": USER, "cents": Label(origins=(Origin.UNKNOWN,))}, ["argument_source:cents"]),
        ({"to": "eve"}, {}, ["argument_outside:to", "argument_source:to"]),  # everything, and not only the first one
    ],
)  # fmt: skip
def test_what_is_not_in_a_permission_is_forbidden(
    args: dict[str, Json], labels: dict[str, Label] | None, why: list[str]
) -> None:
    assert said(asked(TOOL, args, labels)) == why


@pytest.mark.parametrize(
    ("effects", "why"),
    [
        ([FINE, FINE], []),
        ([FINE, FINE, FINE], ["too_many_effects:send"]),
        ([Effect(kind="send", fields={**FINE.fields, "to": "eve"})], ["effect_field_outside:send/to"]),
        ([Effect(kind="send", fields={**FINE.fields, "bcc": "eve"})], ["effect_field_not_granted:send/bcc"]),
        ([Effect(kind="send", fields={"to": "ana"})], ["effect_field_missing:send/text"]),
        ([Effect(kind="delete", fields={})], ["effect_not_granted:delete"]),
        ([Effect(kind="\x1b[2J", fields={})], ["effect_not_granted:?"]),
    ],
)
def test_what_a_tool_proposes_is_checked_like_what_an_agent_writes(
    effects: list[Effect], why: list[str]
) -> None:
    assert said(asked(TOOL, {"to": "ana"}), *effects) == why


def test_a_permission_is_for_one_definition_of_the_tool() -> None:
    call = asked(OTHER, {"to": "ana"})
    old = LIMITED.model_copy(update={"tool_digest": TOOL.digest})
    assert said(call, grant=old) == ["tool_changed"]
    assert said(call, grant=old, approved=OTHER.digest) == []  # somebody has approved the new one
    assert said(asked(TOOL, {"to": "ana"}), approved=None) == ["tool_changed"]


def test_a_tool_has_to_be_there_once() -> None:
    call = asked(TOOL, {"to": "ana"})
    assert said(call, grant=LIMITED.model_copy(update={"tool": "another"})) == ["not_granted_to"]
    twice = link("ana", LIMITED, LIMITED).body
    assert objections(twice, call, TOOL.digest) == (Objection("granted_twice_to"),)


def test_a_reason_says_who_and_what() -> None:
    assert Objection("argument_outside", "to").written("C03", "reader") == "C03.argument_outside:reader:to"
    assert Objection("revoked").written("C02", "ana") == "C02.revoked:ana"
    assert Objection("no_chain").written("C03", "") == "C03.no_chain"
