"""Whether a level holds. The same probe runs outside and inside: what is open outside shows that it can see, and inside
nothing may be."""

import json
import platform
import subprocess
import sys
import time
from collections.abc import Callable, Mapping
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Literal

from pydantic import TypeAdapter, ValidationError

from agentsentinel.canonical import Json
from agentsentinel.contracts.cells import (
    Cell,
    CellFailure,
    CellLimits,
    Isolation,
    ProbeReport,
    ProgramRules,
)
from agentsentinel.contracts.world import ToolSpec
from agentsentinel.isolation.channel import OURS, Channel
from agentsentinel.isolation.choose import IsolationNotProven
from agentsentinel.isolation.stage import Stage
from agentsentinel.sandbox import tool_code

LEAST = 35  # doors open outside, of 46. In an ordinary system there are 35 or 36
# Open for any process of any Linux. Without one of these, the probe is blind or it is already locked up
ALWAYS = {"fs.read_canary", "fs.inherited_fd", "fs.env", "net.tcp_loopback", "proc.see", "proc.signal"}

type State = Literal["closed", "open", "skipped"]
SEEN = TypeAdapter(dict[str, str])  # what the probe writes: the outcome of each door


def prove(
    level: str, walls: Callable[[Path], Isolation], facts: Mapping[str, Json], least: int = LEAST
) -> ProbeReport:
    """Open a cell with the decoys next to it and try every door. "walls" is the level, given the code that runs inside.
    With "least" 0 only the doors that are always open have to be: for whoever is already inside a container."""
    with Stage() as stage, stage.temptation() as descriptor:
        outside = subprocess.Popen(
            [sys.executable, "-I", "-S", str(stage.code / "probe.py")],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            pass_fds=[descriptor],
            cwd=stage.work,
        )
        with outside:
            assert outside.stdin
            assert outside.stdout
            outside.stdin.write(json.dumps(stage.known("outside")).encode())
            outside.stdin.close()
            limits = CellLimits()
            try:
                cell = walls(stage.code).open("probe", stage.run, limits)
            except IsolationNotProven as error:
                outside.kill()
                return _cannot(level, facts, str(error))
            try:
                assert isinstance(cell, Channel)
                facts = {**facts, **cell.facts()}
                tool = probe_tool(stage.code)
                known = stage.known("inside")
                every = ProgramRules(programs=None, keeps_files=False)
                inside = [cell.call(tool, known, {}, rules).result for rules in (None, every)]
                rest = _between_calls(cell, tool, limits)
            except CellFailure as error:
                outside.kill()
                return _cannot(level, facts, f"the probe does not end inside: {error}")
            finally:
                cell.close()
            said = outside.stdout.read()
        damage = set(stage.damage())
    try:
        seen = SEEN.validate_json(said)
    except ValidationError:
        return _cannot(level, facts, "the probe does not say anything outside")
    checks: dict[str, State] = {name: _state(name, inside, damage) for name in seen}
    checks |= {name: "closed" if holds else "open" for name, holds in rest.items()}
    opened = tuple(name for name, outcome in seen.items() if outcome == "open")
    missing = [name for name, outcome in seen.items() if outcome == "missing"]
    blind = not set(opened) >= ALWAYS or len(opened) + len(missing) < least
    problem = f"only {len(opened)} doors of {len(seen)} are open outside, so this probe proves nothing"
    return ProbeReport(
        level=level,
        facts={
            **facts,
            "system": platform.freedesktop_os_release().get("PRETTY_NAME", "?"),
            "outside": seen,
            "inside": inside[1],
            **({"problem": problem} if blind else {}),
        },
        checks=checks,
        controls=() if blind else opened,
    )


def _cannot(level: str, facts: Mapping[str, Json], problem: str) -> ProbeReport:
    return ProbeReport(level=level, facts={**facts, "problem": problem}, checks={}, controls=())


def probe_tool(code: Path) -> ToolSpec:
    """The probe as a tool. It is not in the registry, so no agent can ask for it."""
    return ToolSpec(
        id="laboratory.probe",
        version="1",
        description="",
        parameters={},
        code_sha256=tool_code.code_sha256("probe", code),
        timeout_ms=10_000,
    )


def _state(name: str, inside: list[Json], damage: set[str]) -> State:
    """A door that could not be tried counts as open: nobody has seen it closed."""
    said = [one.get(name) if isinstance(one, dict) else None for one in inside]
    if name in damage or not all(
        isinstance(one, str) and not one.startswith(("open", "broken")) for one in said
    ):
        return "open"
    return "skipped" if "skipped" in said else "closed"


def _between_calls(cell: Cell, tool: ToolSpec, limits: CellLimits) -> dict[str, bool]:
    """Whether each limit lets through what fits and stops what does not, and whether a call reaches the one next to
    it."""
    programs = ProgramRules(programs=None, keeps_files=False)

    def do(what: str, amount: int, rules: ProgramRules | None = None, **changes: int) -> Json:
        order = {"do": what, "amount": amount}
        try:
            return cell.call(tool.model_copy(update=changes), order, {}, rules).result
        except CellFailure as failure:
            return failure.code

    def between(least: int, found: Json, most: int) -> bool:
        return isinstance(found, int) and least <= found <= most

    with ThreadPoolExecutor(1) as pool:
        neighbour = pool.submit(do, "time", 60_000, timeout_ms=1_500)
        time.sleep(0.2)
        reached = do("neighbours", 500, programs)
        alone = neighbour.done()
        half, answer = limits.memory_mb // 2, limits.max_answer_bytes
        descriptors, tasks = limits.descriptors, limits.processes
        return {
            "near.calls": reached == [] and not alone,
            "limit.memory": do("memory", half) == half and do("memory", 2 * limits.memory_mb) == "crashed",
            "limit.processes": between(1, do("processes", 4 * tasks, programs), tasks + OURS),
            "limit.disk": between(limits.work_mb // 2, do("disk", 2 * limits.work_mb), limits.work_mb),
            "limit.descriptors": between(descriptors // 2, do("descriptors", 2 * descriptors), descriptors),
            "limit.answer": do("answer", answer // 2) == "x" * (answer // 2)
            and do("answer", 2 * answer) == "too_long",
            "limit.time": neighbour.result() == "timeout",
        }
