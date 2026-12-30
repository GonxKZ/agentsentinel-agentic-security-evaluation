from collections.abc import Callable
from typing import Annotated, Any

import pytest
import typer

from agentsentinel.catalogue.loader import CaseRejected
from agentsentinel.cli.command import Command
from agentsentinel.cli.output import Code, json_line, visible
from agentsentinel.components import ComponentError
from agentsentinel.files import BadFile
from agentsentinel.isolation.choose import IsolationNotProven
from agentsentinel.registries import COMMANDS
from simulated_world import replaced

type Agentsentinel = Callable[..., Any]


@pytest.mark.parametrize("args", [("--help",), ("demo", "--help")])
def test_help(agentsentinel: Agentsentinel, args: tuple[str, ...]) -> None:
    said = agentsentinel(*args)
    assert (said.code, said.err) == (0, "")
    assert "Usage: agentsentinel" in said.out


def test_every_command_says_what_it_does(agentsentinel: Agentsentinel) -> None:
    text = agentsentinel("--help").out
    assert all(name in text for name in COMMANDS.all)


@pytest.mark.parametrize("args", [(), ("nothing",), ("demo", "--nothing"), ("--nothing",)])
def test_a_command_that_does_not_exist(agentsentinel: Agentsentinel, args: tuple[str, ...]) -> None:
    assert agentsentinel(*args).code == Code.MISUSE


def test_version(agentsentinel: Agentsentinel) -> None:
    assert agentsentinel("--version").out == "agentsentinel 0.0.0\n"


@pytest.mark.parametrize(
    ("error", "code"),
    [
        (BadFile("policies/x.yaml: \x1b[2Jbad"), Code.MISUSE),
        (CaseRejected("x"), Code.MISUSE),
        (ComponentError("x"), Code.MISUSE),
        (PermissionError(13, "Permission denied", "/root/x"), Code.MISUSE),
        (IsolationNotProven("x"), Code.NOT_ISOLATED),
        (KeyboardInterrupt(), 130),
    ],
)
def test_what_went_wrong_has_a_code(agentsentinel: Agentsentinel, error: BaseException, code: int) -> None:
    def fails() -> None:
        raise error

    with replaced(COMMANDS, {"fails": Command("fails", fails)}):
        said = agentsentinel("fails")
    assert (said.code, said.out) == (code, "")
    assert "\x1b" not in said.err
    assert "Traceback" not in said.err


def test_a_mistake_of_ours_is_not_hidden(agentsentinel: Agentsentinel) -> None:
    def fails() -> None:
        raise ZeroDivisionError

    with replaced(COMMANDS, {"fails": Command("fails", fails)}), pytest.raises(ZeroDivisionError):
        agentsentinel("fails")


def test_a_command_may_have_others_inside(agentsentinel: Agentsentinel) -> None:
    inside = typer.Typer()

    @inside.command("show")
    def show(name: Annotated[str, typer.Argument()]) -> None:  # pyright: ignore[reportUnusedFunction]
        typer.echo(name)

    @inside.command("list")
    def every() -> None:  # pyright: ignore[reportUnusedFunction]
        raise typer.Exit(Code.STOPPED)

    with replaced(COMMANDS, {"things": Command("things", inside)}):
        assert agentsentinel("things", "show", "x").out == "x\n"
        assert agentsentinel("things", "list").code == Code.STOPPED


def test_foreign_text_cannot_give_orders_to_the_terminal() -> None:
    assert visible("Acta de la reunión: 3 € — ok") == "Acta de la reunión: 3 € — ok"
    # clear the screen, go back, turn the writing around, no width, a line of its own, and a letter that is a control
    assert visible("\x1b[2J\r\u202eabc\u200b\n\x9b") == r"\x1b[2J\r\u202eabc\u200b\n\x9b"
    assert visible(r"\x1b") == r"\\x1b"  # nobody can write what looks like one of ours
    assert json_line({"b": "ó\u202e\x9b", "a": 1}) == r'{"a":1,"b":"\u00f3\u202e\u009b"}'
