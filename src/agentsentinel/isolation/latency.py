"""What a level costs: how long a cell takes to start, and a call that does nothing."""

import os
import statistics
import time
from pathlib import Path
from tempfile import TemporaryDirectory

from agentsentinel.canonical import Json
from agentsentinel.contracts.cells import CellLimits, Isolation
from agentsentinel.isolation.proof import probe_tool
from agentsentinel.isolation.stage import SANDBOX

CALLS = 50


def measured(isolation: Isolation) -> dict[str, Json]:
    """In whole milliseconds. A time without what else the machine had to do says nothing, so it goes next to it."""
    before, tool = os.getloadavg(), probe_tool(SANDBOX)
    with TemporaryDirectory(prefix="agentsentinel-latency-") as folder:
        began = time.perf_counter()
        cell = isolation.open("latency", Path(folder), CellLimits())
        started = time.perf_counter() - began
        try:
            took = list[float]()
            for _ in range(CALLS):
                began = time.perf_counter()
                cell.call(tool, {"do": "time", "amount": 0}, {}, None)
                took.append(time.perf_counter() - began)
        finally:
            cell.close()
    return {
        "calls": CALLS,
        "start_ms": round(started * 1000),
        "call_ms": {
            "median": round(statistics.median(took) * 1000),
            "95 %": round(statistics.quantiles(took, n=20)[-1] * 1000),
            "longest": round(max(took) * 1000),
        },
        "load": [round(one) for one in (before[0], os.getloadavg()[0])],
        "processors": os.cpu_count(),
    }
