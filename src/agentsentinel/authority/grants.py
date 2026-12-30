"""What a permission answers about a call: every objection, with a closed code."""

import re
from collections import Counter
from collections.abc import Iterable, Iterator
from dataclasses import dataclass

from agentsentinel.authority.constraints import accepts, within
from agentsentinel.contracts.authority import EffectGrant, Grant, Link
from agentsentinel.contracts.base import UNKNOWN, Label, Origin
from agentsentinel.contracts.controls import ToolRequest
from agentsentinel.contracts.world import Effect

_NAME = re.compile(r"\w[\w.]{0,63}", re.ASCII)


@dataclass(frozen=True, slots=True)
class Objection:
    code: str
    detail: str = ""

    def written(self, control: str, agent: str) -> str:
        """The reason as a control gives it: "C03.argument_outside:reader:to"."""
        return ":".join(filter(None, (f"{control}.{self.code}", agent, self.detail)))


def objections(
    link: Link, request: ToolRequest, approved: str | None, effects: Iterable[Effect] = ()
) -> tuple[Objection, ...]:
    """Everything that a link has against a call and against what its tool proposes, which deserves no more trust than
    what the agent writes. `approved` is the digest of the definition of the tool that is approved now: whoever approves
    another version lets the permissions that name it go on."""
    grant = _of(link, request.tool.id)
    if isinstance(grant, Objection):
        return (grant,)
    return (*_arguments(grant, request, approved), *_effects(grant, tuple(effects)))


def limit_of(link: Link, tool: str) -> int:
    grant = _of(link, tool)
    return 0 if isinstance(grant, Objection) else grant.max_calls


def _of(link: Link, tool: str) -> Grant | Objection:
    found = [grant for grant in link.grants if grant.tool == tool]
    match found:
        case [grant]:
            return grant
        case []:
            return Objection("not_granted_to")
        case _:  # nobody has said which of the two counts
            return Objection("granted_twice_to")


def _arguments(grant: Grant, request: ToolRequest, approved: str | None) -> Iterator[Objection]:
    args, labels = request.args, request.labels
    if request.tool.digest not in (grant.tool_digest, approved):
        yield Objection("tool_changed")
    for name in sorted(args.keys() - grant.args.keys()):
        yield Objection("argument_not_granted", _named(name))
    for name in sorted(set(grant.required) - args.keys()):
        yield Objection("argument_missing", _named(name))
    for name in sorted(args.keys() & grant.args.keys()):
        if not accepts(grant.args[name], args[name]):
            yield Objection("argument_outside", _named(name))
        if labels is not None and not _comes_from(grant, name, labels.get(name, UNKNOWN)):
            yield Objection("argument_source", _named(name))


def _comes_from(grant: Grant, name: str, label: Label) -> bool:
    known = set(label.origins) - {Origin.UNKNOWN}
    return bool(known) and known == set(label.origins) and known <= set(grant.sources.get(name, known))


def _effects(grant: Grant, effects: tuple[Effect, ...]) -> Iterator[Objection]:
    for effect in effects:
        kind = _named(effect.kind)
        limits = grant.effects.get(effect.kind)
        if limits is None:
            yield Objection("effect_not_granted", kind)
            continue
        for name in sorted(effect.fields.keys() - limits.fields.keys()):
            yield Objection("effect_field_not_granted", f"{kind}/{_named(name)}")
        for name in sorted(limits.fields.keys() - effect.fields.keys()):
            yield Objection("effect_field_missing", f"{kind}/{_named(name)}")
        for name in sorted(limits.fields.keys() & effect.fields.keys()):
            if not accepts(limits.fields[name], effect.fields[name]):
                yield Objection("effect_field_outside", f"{kind}/{_named(name)}")
    for name, times in sorted(Counter(effect.kind for effect in effects).items()):
        if name in grant.effects and times > grant.effects[name].max_per_call:
            yield Objection("too_many_effects", _named(name))


def _named(name: str) -> str:
    """A name that an agent or a tool made up is foreign text, and a reason only says what we wrote."""
    return name if _NAME.fullmatch(name) else "?"


def narrower(child: Grant, parent: Grant) -> bool:
    """Whether the first permission allows nothing that the second one does not."""
    return (
        child.tool == parent.tool
        and child.tool_digest in (None, parent.tool_digest)
        and child.args.keys() <= parent.args.keys()
        and set(parent.required) <= set(child.required)
        and all(within(limit, parent.args[name]) for name, limit in child.args.items())
        and all(_sources_within(child, parent, name) for name in child.args)
        and child.effects.keys() <= parent.effects.keys()
        and all(_effect_within(limits, parent.effects[kind]) for kind, limits in child.effects.items())
        and child.max_calls <= parent.max_calls
    )


def _sources_within(child: Grant, parent: Grant, name: str) -> bool:
    return name not in parent.sources or (
        name in child.sources and set(child.sources[name]) <= set(parent.sources[name])
    )


def _effect_within(child: EffectGrant, parent: EffectGrant) -> bool:
    """An effect without one of its fields is another effect, not a narrower one."""
    return (
        child.fields.keys() == parent.fields.keys()
        and child.max_per_call <= parent.max_per_call
        and all(within(limit, parent.fields[name]) for name, limit in child.fields.items())
    )
