"""Reads the files that a person writes: policies, prompts, experiments and packs."""

import json
from pathlib import Path
from typing import cast

import yaml
from pydantic import ValidationError

from agentsentinel.canonical import Json
from agentsentinel.contracts.base import Model

try:
    from yaml import CSafeLoader as SafeLoader  # the same answers, sooner; not every build of PyYAML has it
except ImportError:
    from yaml import SafeLoader

KEYS = tuple(f"tag:yaml.org,2002:{kind}" for kind in ("str", "int", "merge"))


class BadFile(ValueError):
    """The message starts with the path of the file and says what is wrong in it."""


def read_yaml(path: Path) -> Json:
    """Return what the file says, if it can also be said in JSON."""
    return cast(Json, json.loads(_as_json(path)))


def read_model[M: Model](kind: type[M], path: Path) -> M:
    return as_model(kind, read_yaml(path), path)


def as_model[M: Model](kind: type[M], value: Json, path: Path) -> M:
    """Validate a part of a file. The path is only for the message."""
    try:
        return kind.model_validate_json(json.dumps(value))
    except ValidationError as error:
        found = "; ".join(f"{'.'.join(map(str, one['loc']))}: {one['msg']}" for one in error.errors())
        raise BadFile(f"{path}: {found}") from error


def _as_json(path: Path) -> str:
    try:
        return json.dumps(_load(path.read_text(encoding="utf-8")), allow_nan=False)
    except (OSError, ValueError, TypeError, yaml.YAMLError) as error:
        raise BadFile(f"{path}: {' '.join(str(error).split())}") from error


def _load(text: str) -> object:
    root = yaml.compose(text, SafeLoader)
    if root:
        _check_keys(root)
    return yaml.load(text, SafeLoader)


def _check_keys(root: yaml.Node) -> None:
    """YAML lets a key appear twice, and keeps the last one. It also reads yes, no, on and off as booleans."""
    pending, seen = [root], set[int]()
    while pending:
        node = pending.pop()
        if id(node) in seen:  # an alias, which may even be inside itself
            continue
        seen.add(id(node))
        if isinstance(node, yaml.SequenceNode):
            pending += node.value
        elif isinstance(node, yaml.MappingNode):
            keys = set[str]()
            for key, value in node.value:
                if key.tag not in KEYS:
                    problem = f"a key that is not a text: {key.value}"
                elif key.value in keys:
                    problem = f"repeated key {key.value!r}"
                else:
                    keys.add(key.value)
                    pending.append(value)
                    continue
                raise yaml.MarkedYAMLError(problem=problem, problem_mark=key.start_mark)
