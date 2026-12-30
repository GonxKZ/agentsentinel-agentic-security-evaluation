"""The emergency stop. It asks nobody: it finds the cells by what each one left written, ends their processes from
outside, and only then leaves the order, so that whoever plays the run closes its record. It works when that one is
hung."""

import secrets
from collections.abc import Sequence
from dataclasses import dataclass, replace
from pathlib import Path

from agentsentinel.contracts.live import Order
from agentsentinel.isolation import runner
from agentsentinel.isolation.choose import IsolationNotProven
from agentsentinel.isolation.live import Place, kill_group, places, slice_group


@dataclass(frozen=True, slots=True)
class Stopped:
    run: str
    level: str
    dead: bool  # nothing of its cell is left
    order: Path | None = None  # nothing if it could not be written, which does not save anybody


def stop_run(wanted: str, who: str) -> list[Stopped]:
    """By its name or by its folder. Runs of different batches can have the same name, and then all of them end."""
    folder = Path(wanted).resolve()
    return _stop([one for one in places() if _name(one) == wanted or one.run.resolve() == folder], who)


def stop_all(who: str) -> list[Stopped]:
    """Every cell of this user, also one that is still starting or whose entry has been lost."""
    found, swept = list(places()), kill_group(slice_group())
    stopped = _stop(found, who)
    for container in _containers():
        swept &= runner.kill(container)
    return stopped if swept else [*stopped, Stopped("?", "?", dead=False)]


def _stop(found: Sequence[Place], who: str) -> list[Stopped]:
    """First everything ends, and then it is written down."""
    ended = [(one, Stopped(_name(one), one.level, _end(one))) for one in found]
    stopped = [replace(result, order=_leave_order(place.run, who)) for place, result in ended]
    for place, result in ended:
        if result.dead:  # whoever opened it may not be there any more to do this
            place.remove()
    return stopped


def _name(place: Place) -> str:
    live = place.read()
    return live.run if live else place.run.name


def _end(place: Place) -> bool:
    return runner.stop(place) if place.level == "container" else kill_group(_group(place))


def _group(place: Place) -> Path:
    """The one that its file says, unless somebody has changed it. That does not save the run, nor ends another."""
    live, expected = place.read(), slice_group() / place.scope
    said = Path(live.cgroup) if live and live.cgroup else expected
    return said if (said.parent.name, said.name) == (expected.parent.name, expected.name) else expected


def _containers() -> list[str]:
    try:
        ours = f"label=com.docker.compose.project={runner.project()}"
        return runner.docker("ps", "--quiet", "--filter", ours).split()
    except IsolationNotProven:  # without Docker there is none
        return []


def _leave_order(run: Path, who: str) -> Path | None:
    order = run / "orders" / f"stop-{secrets.token_hex(4)}.json"
    half = order.with_suffix(".half")
    try:
        order.parent.mkdir(mode=0o700, exist_ok=True)
        half.write_text(Order(kind="stop", who=who).model_dump_json())
        half.replace(order)  # all of it or nothing, because somebody is looking
    except OSError:
        return None
    return order
