"""How another process talks to a run in progress: files in its directory, which only its owner can open.

    <out>/<episode>/  record.jsonl  live.json  approvals/  orders/  cost.json
    <out>/checkpoints/<episode>.json    <out>/receipts/<episode>/<name>.json

The mediator writes the record and reads approvals and orders before each step. The command line and the API do the
opposite. When a batch ends, contracts/results.py says what is left next to the episodes.
"""

from typing import Literal

from agentsentinel.contracts.base import Model


def episode_name(case: str, arm: str, key: int) -> str:
    """The directory of an episode, which is also the id of its run."""
    return f"{case}-{arm}-k{key}"


class LiveRun(Model):
    """live.json: what stop needs to find the processes without asking the mediator."""

    run: str
    level: str
    pid: int
    cgroup: str | None = None  # path of the control group, at the host level
    container: str | None = None  # id, at the container level


class Order(Model):
    """orders/<name>.json. Whoever stops a run kills it first and leaves this afterwards, so that it is written down."""

    kind: Literal["stop", "revoke"]
    who: str
    why: str = ""
    link: str | None = None  # only to revoke


class Receipt(Model):
    """orders/<name>.receipt.json: the signed promise that the order is in the record. Whoever gave it keeps a copy in
    receipts/, and that is how a record that leaves it out is caught."""

    run: str
    seq: int
    entry: str  # hash of the line
    signature: str  # as that of the checkpoint
