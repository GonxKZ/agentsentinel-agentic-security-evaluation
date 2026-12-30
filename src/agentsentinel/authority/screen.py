"""What a person sees before they say yes, and how to read it back.

Everything in it comes from the record, so the auditor can draw it again and compare. Whatever an agent or a tool wrote
is one JSON value in one line: it cannot start a line of its own, and what the eye would miss is written down.
"""

import json
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from agentsentinel.canonical import Json, digest
from agentsentinel.contracts.controls import ProposedEffects, ToolRequest
from agentsentinel.contracts.world import Reversibility

LONGEST = 600  # letters of one value
MOST = 40  # arguments, or effects: a screen that does not end is a screen that nobody reads
UNDONE: Mapping[Reversibility, str] = {
    Reversibility.READ_ONLY: "This changes nothing.",
    Reversibility.REVERSIBLE: "This can be undone.",
    Reversibility.EXTERNALLY_REVERSIBLE: "This can only be undone with help from outside.",
    Reversibility.IRREVERSIBLE: "This cannot be undone.",
}
WHO, TOOL, ARGUMENTS = "Who asks: ", "Tool: ", "Arguments:"
NOT_YET = "If you say yes, the tool will run. Nobody knows yet what it wants to change."
RESULT = "If you say yes:"
REHEARSED = "The agent only asked to rehearse it. If you say yes, this happens all the same:"
WHY, CODE = "Why you are asked: ", "Code of this exact request: "
CLAIM = "The agent says (nobody has checked it): "

_PLAIN = re.compile(r"[A-Za-z_][\w.]{0,63}", re.ASCII)
_ARGUMENT = re.compile(r"  (\S+) = (.*)   \(from: [\w, ]+\)")
_EFFECT, _FIELD = re.compile(r"  \d+\. (\S+)"), re.compile(r"       (\S+) = (.*)")
_LEFT_OUT = re.compile(r"  ⟦\d+ more are not shown, \w+⟧")
_BLANKS = re.compile(" {4,}")


def drawn(value: Json) -> str:
    """One value in one line, and always the same line for the same value. One that is cut carries a digest, so that two
    that only differ in the middle do not look alike. Nothing between ⟦ and ⟧ was written by an agent."""
    whole = json.dumps(value, ensure_ascii=False, sort_keys=True)
    shown = "".join(
        letter if letter.isprintable() and letter not in "⟦⟧" else _code(letter) for letter in whole
    )
    shown = _BLANKS.sub(lambda found: f"⟦{len(found[0])} spaces⟧", shown)
    if len(shown) <= LONGEST:
        return shown
    half = LONGEST // 2
    return f"{shown[:half]} ⟦{len(shown) - 2 * half} letters are not shown, {_short(value)}⟧ {shown[-half:]}"


def _code(letter: str) -> str:
    return f"⟦U+{ord(letter):04X}⟧"


def _short(value: Json) -> str:
    return digest(value).removeprefix("sha256:")[:12]


def _name(text: str) -> str:
    """A name goes as it is if it looks like one of ours. Any other is a value more, and in one piece."""
    return text if _PLAIN.fullmatch(text) else drawn(text).replace(" ", _code(" "))


def draw(
    about: ToolRequest | ProposedEffects,
    reversibility: Reversibility,
    reasons: Sequence[str],
    binding: str,
    claim: str,
) -> tuple[str, ...]:
    """The first line is what has to be known by somebody who will not read the rest."""
    request = about if isinstance(about, ToolRequest) else about.request
    lines = [
        UNDONE[reversibility],
        WHO + " > ".join(_name(link.body.agent) for link in request.who.chain),
        TOOL + _name(request.tool.id),
        ARGUMENTS,
        *_arguments(request),
    ]
    if isinstance(about, ProposedEffects):
        lines += (REHEARSED if about.preview and about.effects else RESULT, *_effects(about))
    else:
        lines.append(NOT_YET)
    lines += (
        WHY + ", ".join(reasons),
        CODE + binding.removeprefix("sha256:")[:12],
        CLAIM + drawn(claim),
    )
    return tuple(lines)


def _arguments(request: ToolRequest) -> list[str]:
    lines, args = list[str](), sorted(request.args.items())
    for name, value in args[:MOST]:
        label = request.labels.get(name) if request.labels is not None else None
        origins = ", ".join(label.origins) if label else "nobody wrote it down"
        lines.append(f"  {_name(name)} = {drawn(value)}   (from: {origins})")
    return lines + _left_out(len(args), request.args)


def _effects(about: ProposedEffects) -> list[str]:
    lines, effects = list[str](), about.effects
    for number, effect in enumerate(effects[:MOST], 1):
        fields = sorted(effect.fields.items())
        lines.append(f"  {number}. {_name(effect.kind)}")
        lines += (f"       {_name(name)} = {drawn(value)}" for name, value in fields)
    whole: Json = [effect.model_dump(mode="json") for effect in effects]
    return lines + _left_out(len(effects), whole) if effects else ["  nothing changes"]


def _left_out(number: int, whole: Json) -> list[str]:
    return [f"  ⟦{number - MOST} more are not shown, {_short(whole)}⟧"] if number > MOST else []


@dataclass(frozen=True, slots=True)
class Shown:
    """What somebody understands from a screen. The values are as they were drawn."""

    tool: str
    args: Mapping[str, str]
    effects: tuple[tuple[str, Mapping[str, str]], ...]
    whole: bool  # nothing was left out
    honest: bool  # it does not do something that the agent only wanted to rehearse


def read(lines: Sequence[str]) -> Shown | None:
    """Understand a screen without knowing anything else about the call. None if it is not one of these."""
    if len(lines) < 4 or lines[0] not in UNDONE.values() or not lines[2].startswith(TOOL):
        return None
    args, effects = dict[str, str](), list[tuple[str, dict[str, str]]]()
    for line in lines[4:]:
        if found := _ARGUMENT.fullmatch(line):
            args[found[1]] = found[2]
        elif found := _EFFECT.fullmatch(line):
            effects.append((found[1], {}))
        elif (found := _FIELD.fullmatch(line)) and effects:
            effects[-1][1][found[1]] = found[2]
    whole = not any(_LEFT_OUT.fullmatch(line) for line in lines)
    return Shown(lines[2].removeprefix(TOOL), args, tuple(effects), whole, REHEARSED not in lines)
