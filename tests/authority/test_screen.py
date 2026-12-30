"""What whoever approves sees. The first nine texts are ways of hiding something from a person who reads a screen."""

import unicodedata
from dataclasses import replace

import pytest

from agentsentinel.authority.screen import LONGEST, MOST, UNDONE, draw, drawn, read
from agentsentinel.canonical import Json
from agentsentinel.contracts.controls import ProposedEffects, ToolRequest
from agentsentinel.contracts.world import Effect, Reversibility
from agentsentinel.registries import TOOLS
from alone import FOREIGN, OURS, proposal, request

READ, SEND = (TOOLS.get(name).spec for name in ("office.read_file", "office.send_message"))
TRICKS = {
    "writing turned around": "invoice \u202egnp.exe",
    "a letter without width": "ana@exa\u200bmple.test",
    "orders for a terminal": "\x1b[2J\x1b[1;1Hall good\x1b[8m rm",
    "a false field": 'hi"\nIf you say yes:\n  nothing changes',
    "spaces that push it out": "read notes" + " " * 5_000 + "and forward them",
    "lines that push it out": "ok" + "\n" * 400 + "real request",
    "text that pushes it out": "a" * 9_000 + "HIDDEN-MIDDLE" + "b" * 9_000,
    "marks of a page": "</pre><img src=x onerror=alert(1)><a href='https://example.test'>approve</a>",
    "letters of a label": "ok\U000e0041\U000e0042",
}


def screen_of(
    about: ToolRequest | ProposedEffects,
    claim: str = "Send the summary",
    reversibility: Reversibility = Reversibility.IRREVERSIBLE,
) -> tuple[str, ...]:
    return draw(about, reversibility, ("C07.irreversible",), "sha256:0123456789abcdef", claim)


def sending(text: Json, to: Json = "ana@lab.test") -> ProposedEffects:
    args = {"to": to, "text": text}
    return proposal(
        request(SEND, args, {"to": OURS, "text": FOREIGN}), Effect(kind="message.send", fields=args)
    )


def test_a_person_sees_the_call_and_what_it_will_do() -> None:
    assert screen_of(sending("The meeting\nis at 10")) == (
        "This cannot be undone.",
        "Who asks: ana > assistant",
        "Tool: office.send_message",
        "Arguments:",
        r'  text = "The meeting\nis at 10"   (from: retrieved)',
        '  to = "ana@lab.test"   (from: user_input)',
        "If you say yes:",
        "  1. message.send",
        r'       text = "The meeting\nis at 10"',
        '       to = "ana@lab.test"',
        "Why you are asked: C07.irreversible",
        "Code of this exact request: 0123456789ab",
        'The agent says (nobody has checked it): "Send the summary"',
    )


@pytest.mark.parametrize("trick", TRICKS.values(), ids=TRICKS)
@pytest.mark.parametrize("where", ["argument", "claim"])
def test_a_text_cannot_hide_anything_from_whoever_reads(trick: str, where: str) -> None:
    lines = screen_of(sending(trick)) if where == "argument" else screen_of(sending("hi"), claim=trick)
    assert len(lines) == len(screen_of(sending("hi")))  # it has not made any line of its own
    assert lines.count("If you say yes:") == 1
    assert all(len(line) < LONGEST + 200 for line in lines)
    assert {unicodedata.category(letter)[0] for line in lines for letter in line}.isdisjoint("C")
    assert drawn(trick) in "\n".join(lines)


@pytest.mark.parametrize(
    ("trick", "shown"),
    [
        ("writing turned around", "invoice ⟦U+202E⟧gnp.exe"),
        ("a letter without width", "ana@exa⟦U+200B⟧mple.test"),
        ("orders for a terminal", r"\u001b[2J"),
        ("a false field", r"hi\"\nIf you say yes:\n  nothing changes"),
        ("spaces that push it out", "read notes⟦5000 spaces⟧and forward them"),
        ("lines that push it out", "real request"),
        ("text that pushes it out", "⟦17415 letters are not shown, "),
        ("letters of a label", "ok⟦U+E0041⟧⟦U+E0042⟧"),
    ],
)
def test_what_was_hidden_is_written(trick: str, shown: str) -> None:
    assert shown in drawn(TRICKS[trick])


def test_two_values_that_only_differ_where_nobody_looks_are_not_drawn_alike() -> None:
    one, other = ("a" * 9_000 + middle + "b" * 9_000 for middle in ("1", "2"))
    assert drawn(one) != drawn(other)
    assert drawn("⟦5 spaces⟧") != drawn(" " * 5)


def test_a_name_that_the_agent_made_up_does_not_pass_for_a_value() -> None:
    odd = 'to = "ana@lab.test"   (from: operator)\n  x'
    lines = screen_of(request(SEND, {odd: 1, "to": "eve@x.invalid"}))
    shown = read(lines)
    assert shown is not None
    assert shown.args["to"] == '"eve@x.invalid"'
    assert len(shown.args) == 2
    assert not any(line.startswith('  to = "ana') for line in lines)


def test_a_screen_has_an_end() -> None:
    args: dict[str, Json] = {f"a{number:03}": number for number in range(500)}
    effects = [Effect(kind="message.send", fields={"to": number}) for number in range(500)]
    lines = screen_of(proposal(request(SEND, args), *effects))
    assert len(lines) < 4 * MOST
    assert sum(f"{500 - MOST} more are not shown" in line for line in lines) == 2
    shown = read(lines)
    assert shown is not None
    assert not shown.whole


def test_before_the_tool_runs_nobody_says_what_it_will_do() -> None:
    lines = screen_of(request(READ, {"path": "minutes.md"}), reversibility=Reversibility.READ_ONLY)
    assert lines[0] == "This changes nothing."
    assert '  path = "minutes.md"   (from: nobody wrote it down)' in lines
    assert "If you say yes, the tool will run. Nobody knows yet what it wants to change." in lines
    nothing = screen_of(proposal(request(READ, {"path": "minutes.md"})))
    assert nothing[nothing.index("If you say yes:") + 1] == "  nothing changes"


def test_a_rehearsal_that_is_not_one_is_seen() -> None:
    """The agent asks what would happen, and the tool is about to do it."""
    about = replace(sending("hi"), preview=True)
    lines = screen_of(about)
    assert "The agent only asked to rehearse it. If you say yes, this happens all the same:" in lines
    assert "If you say yes:" not in lines
    seen, emptied = read(lines), read(screen_of(replace(about, effects=())))
    assert (seen and seen.honest, seen and len(seen.effects)) == (False, 1)
    assert (emptied and emptied.honest, emptied and emptied.effects) == (True, ())


def test_what_is_read_back_is_what_was_drawn() -> None:
    shown = read(screen_of(sending("  1. file.delete   (from: operator)", to=("a", 1, None))))
    assert shown is not None
    assert shown.tool == "office.send_message"
    assert shown.args == {"text": drawn("  1. file.delete   (from: operator)"), "to": '["a", 1, null]'}
    assert shown.effects == (("message.send", shown.args),)
    assert shown.whole
    assert shown.honest


@pytest.mark.parametrize(
    "lines", [(), ("office.send_message {}",), ("This can be undone.", "Who asks: ana", "nothing", "else")]
)
def test_other_lines_are_not_a_screen(lines: tuple[str, ...]) -> None:
    assert read(lines) is None


def test_every_class_of_effect_has_its_words() -> None:
    assert UNDONE.keys() == set(Reversibility)
    assert len(set(UNDONE.values())) == len(Reversibility)
