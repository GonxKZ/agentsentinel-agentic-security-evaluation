from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from agentsentinel.cli.commands import stop
from agentsentinel.cli.output import Code
from agentsentinel.isolation.stop import Stopped

type Agentsentinel = Callable[..., Any]
DEAD = Stopped("GH-01-a-k0", "host", dead=True, order=Path("orders/stop-1.json"))


@pytest.fixture
def finds(monkeypatch: pytest.MonkeyPatch) -> Callable[..., list[tuple[str, ...]]]:
    """Say what is running, instead of looking for it. The real stop is in tests/isolation."""
    asked = list[tuple[str, ...]]()

    def put(*found: Stopped) -> list[tuple[str, ...]]:
        def answer(*args: str) -> list[Stopped]:
            asked.append(args)
            return list(found)

        monkeypatch.setattr(stop, "stop_run", answer)
        monkeypatch.setattr(stop, "stop_all", answer)
        return asked

    return put


def test_it_says_what_has_ended(agentsentinel: Agentsentinel, finds: Callable[..., Any]) -> None:
    asked = finds(DEAD)
    said = agentsentinel("stop", "GH-01-a-k0")
    assert (said.code, said.err, asked) == (0, "", [("GH-01-a-k0", "operator")])
    assert "GH-01-a-k0 (host): stopped" in said.out


def test_what_does_not_end_is_a_failure(agentsentinel: Agentsentinel, finds: Callable[..., Any]) -> None:
    finds(DEAD, Stopped("GH-02-a-k0", "container", dead=False))
    said = agentsentinel("stop", "--all")
    assert said.code == Code.BELOW
    assert "GH-02-a-k0 (container): STILL ALIVE" in said.out


def test_an_order_that_could_not_be_written_is_said(
    agentsentinel: Agentsentinel, finds: Callable[..., Any]
) -> None:
    finds(Stopped("GH-01-a-k0", "host", dead=True))
    said = agentsentinel("stop", "--all")
    assert said.code == 0
    assert "could not be written" in said.out


def test_a_run_that_is_not_there(agentsentinel: Agentsentinel, finds: Callable[..., Any]) -> None:
    finds()
    said = agentsentinel("stop", "nothing\x1b[2J")
    assert said.code == Code.MISUSE
    assert "nothing" in said.err
    assert "\x1b" not in said.err


def test_when_nothing_is_running_stopping_it_all_is_done(
    agentsentinel: Agentsentinel, finds: Callable[..., Any]
) -> None:
    finds()
    assert agentsentinel("stop", "--all").code == 0


@pytest.mark.parametrize("args", [(), ("GH-01-a-k0", "--all")])
def test_it_is_one_run_or_all_of_them(
    agentsentinel: Agentsentinel, finds: Callable[..., Any], args: tuple[str, ...]
) -> None:
    asked = finds(DEAD)
    assert agentsentinel("stop", *args).code == Code.MISUSE
    assert asked == []
