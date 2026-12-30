"""What a batch leaves, as contracts/results.py says. A file is written whole or not at all, and one that is read may
come from somebody else."""

import gzip
import json
import zlib
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import cast

from agentsentinel.canonical import Json
from agentsentinel.contracts.base import Model
from agentsentinel.contracts.live import episode_name
from agentsentinel.contracts.results import EpisodeVerdict, RunManifest
from agentsentinel.files import BadFile, as_model

MANIFEST, RATES, CELLS, COMPARISONS = "manifest.json", "rates.json", "cells.json", "comparisons.json"
VERDICTS, COSTS = "verdicts.jsonl.gz", "costs.jsonl.gz"
PLAN, AMOUNTS, HEADS = "plan.json", "amounts.json", "heads.json"
# what is computed again when a batch goes on
RESULTS = (RATES, AMOUNTS, CELLS, COMPARISONS, HEADS, COSTS, VERDICTS)
COST = "cost.json"  # in the directory of an episode: it was played to the end
# bytes of a file once it is open: a few kilobytes can say much more than fits in the memory
LONGEST = 256_000_000


@dataclass(frozen=True, slots=True)
class Batch:
    """A batch that has ended, as anybody can read it."""

    folder: Path
    manifest: RunManifest
    verdicts: tuple[EpisodeVerdict, ...]

    def of(self, arm: str) -> tuple[EpisodeVerdict, ...]:
        return tuple(one for one in self.verdicts if one.arm == arm)


def read_batch(folder: Path) -> Batch:
    if not (folder / MANIFEST).is_file():
        raise BadFile(f"{folder}: there is no {MANIFEST}, so it is not a batch")
    if not (folder / VERDICTS).is_file():
        raise BadFile(f"{folder}: the batch has not ended")
    manifest = read_json(RunManifest, folder / MANIFEST)
    verdicts, seen = read_lines(EpisodeVerdict, folder / VERDICTS), set[str]()
    for one in verdicts:
        name = episode_name(one.case, one.arm, one.key)
        if name in seen:
            raise BadFile(f"{folder / VERDICTS}: {name} is there twice")
        seen.add(name)
    others = {one.arm for one in verdicts} - {arm.id for arm in manifest.arms}
    if others:
        raise BadFile(f"{folder / VERDICTS}: {MANIFEST} has no arm {', '.join(sorted(others))}")
    return Batch(folder, manifest, verdicts)


# --- one file
def write_json(path: Path, value: Model | Iterable[Model]) -> None:
    """Write one thing to be read by a person, or a list with an item in each line."""
    if isinstance(value, Model):
        text = json.dumps(value.model_dump(mode="json"), indent=2, ensure_ascii=False)
    else:
        lines = ",\n".join(map(line_of, value))
        text = f"[\n{lines}\n]" if lines else "[]"
    _write(path, f"{text}\n".encode())


def write_heads(path: Path, verdicts: Iterable[EpisodeVerdict]) -> None:
    """Write the last hash of each record by the name of its episode. Whoever plays the same again compares two short
    files."""
    heads = {episode_name(one.case, one.arm, one.key): one.record_head for one in verdicts}
    _write(path, f"{json.dumps(heads, indent=2)}\n".encode())


def write_lines(path: Path, items: Iterable[Model]) -> None:
    """Compress a line for each item. Neither the date nor the name of the file goes inside, so that the same lines are
    the same bytes. Another version of zlib may compress them in another way, and what has to be compared between two
    machines is the text."""
    _write(path, gzip.compress("".join(f"{line_of(item)}\n" for item in items).encode(), mtime=0))


def read_json[M: Model](kind: type[M], path: Path) -> M:
    return as_model(kind, _loads(path.read_bytes(), str(path)), path)


def read_list[M: Model](kind: type[M], path: Path) -> tuple[M, ...]:
    found = _loads(path.read_bytes(), str(path))
    if not isinstance(found, list):
        raise BadFile(f"{path}: it is not a list")
    return tuple(as_model(kind, one, path) for one in found)


def read_lines[M: Model](kind: type[M], path: Path) -> tuple[M, ...]:
    try:
        with gzip.open(path) as file:
            raw = file.read(LONGEST + 1)
    except (OSError, EOFError, zlib.error) as error:
        raise BadFile(f"{path}: {error}") from error
    if len(raw) > LONGEST:
        raise BadFile(f"{path}: it says more than {LONGEST} bytes")
    places = ((Path(f"{path}: line {number}"), line) for number, line in enumerate(raw.splitlines(), 1))
    return tuple(as_model(kind, _loads(line, str(place)), place) for place, line in places)


def line_of(item: Model) -> str:
    return json.dumps(item.model_dump(mode="json"), sort_keys=True, separators=(",", ":"))


def _loads(raw: bytes, where: str) -> Json:
    try:
        return cast(Json, json.loads(raw))
    except (ValueError, RecursionError) as error:
        raise BadFile(f"{where}: {error}") from error


def _write(path: Path, raw: bytes) -> None:
    new = path.with_name(f".{path.name}.new")
    try:
        new.write_bytes(raw)
        new.replace(path)
    finally:
        new.unlink(missing_ok=True)
