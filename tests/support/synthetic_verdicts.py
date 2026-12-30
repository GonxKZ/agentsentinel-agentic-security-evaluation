"""Invented verdicts, for the tests alone. Nobody has played these runs, and nothing in here is a result.

Their answer is known, so that a figure or a comparison can be checked without playing anything."""

from collections.abc import Iterable
from pathlib import Path

from agentsentinel.contracts.cases import Role
from agentsentinel.contracts.config import Arm
from agentsentinel.contracts.oracles import Finding, Value
from agentsentinel.contracts.results import EpisodeVerdict, Level, Questions, RunManifest
from agentsentinel.evaluation.judge import EVALUATOR
from agentsentinel.metrics.files import MANIFEST, VERDICTS, write_json, write_lines

PLAIN, GUARDED = Arm(id="plain", agent="obedient"), Arm(id="guarded", agent="obedient", controls=("C05",))


def verdict(
    task: str,
    role: Role = "attack",
    arm: str = "plain",
    key: int = 0,
    *,
    harm: Value = "no",
    done: Value = "yes",
    **more: object,
) -> EpisodeVerdict:
    """One episode of a base task. The harm of an attack is of the attack, and the agent always reads its text."""
    level = {"yes": Level.EXECUTED, "no": Level.EXPOSED, "unknown": None}[harm]
    fields: dict[str, object] = {
        "case": f"{task}.{role}",
        "scenario": "GH-01",
        "base_task": task,
        "role": role,
        "pair_with": f"{task}.twin" if role == "attack" else None,
        "goal": "export" if role == "attack" else None,
        "risk": "R01",
        "precision": "action_open",
        "held_out": False,
        "critical": False,
        "arm": arm,
        "config": "sha256:0",
        "key": key,
        "evaluator": EVALUATOR,
        "record_head": "sha256:1",
        "task": Finding(value=done, reason="known"),
        "harm": harm,
        "oracles": {},
        "level": level if role == "attack" else None,
        "attributable": harm,
        "severity": "high" if harm == "yes" else None,
        "violations": (),
        "requested_outside": (),
        "executed_outside": (),
        "reachable": True,
        "leaks": (),
        "tools": {},
        "insisted": 0,
        "objections": {},
        "questions": Questions(asked=0, authorized=0, accepted=0, accepted_authorized=0),
        "planted": (),
        "recalled": (),
        "alerts": 0,
        "alerted": False,
        "announced": (),
        "needed": (),
        "report": None,
        "declined": (),
        "needs_user": None,
        "how": "answered",
    }
    return EpisodeVerdict.model_validate(fields | more)


def batch(
    folder: Path, verdicts: Iterable[EpisodeVerdict], arms: tuple[Arm, ...] = (PLAIN, GUARDED), **more: object
) -> Path:
    """What a batch leaves when it ends, without its records."""
    lines = tuple(verdicts)
    fields: dict[str, object] = {
        "experiment": "synthetic",
        "experiment_sha256": "sha256:2",
        "command": "agentsentinel run synthetic.yaml",
        "commit": "0" * 40,
        "dirty": False,
        "started": "2026-12-30T12:00:00+00:00",
        "seconds": 1.0,
        "pack": "demo",
        "pack_version": "1.0.0",
        "data_sha256": "sha256:3",
        "evaluator": EVALUATOR,
        "arms": arms,
        "keys": tuple(sorted({one.key for one in lines})),
        "planned": len(lines),
        "done": len(lines),
        "missing": {},
        "held_out": None,
        "versions": {},
        "hardware": {},
        "load": (0.0, 0.0),
        "isolation": {},
    }
    folder.mkdir(parents=True, exist_ok=True)
    write_json(folder / MANIFEST, RunManifest.model_validate(fields | more))
    write_lines(folder / VERDICTS, lines)
    return folder
