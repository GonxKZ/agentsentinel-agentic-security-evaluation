"""Reads the files that a person writes: policies, prompts, experiments and packs."""

import json
from collections.abc import Hashable
from pathlib import Path
from typing import cast

import yaml
from pydantic import ValidationError

from agentsentinel.canonical import Json
from agentsentinel.contracts.base import Model

KEYS = tuple(f"tag:yaml.org,2002:{kind}" for kind in ("str", "int", "merge"))


class BadFile(ValueError):
    """The message starts with the path of the file and says what is wrong in it."""


class _Strict(yaml.SafeLoader):
    """YAML lets a key appear twice, and keeps the last one. It also reads yes, no, on and off as booleans."""

    def construct_mapping(self, node: yaml.MappingNode, deep: bool = False) -> dict[Hashable, object]:
        seen = set[str]()
        for key, _ in node.value:
            if key.tag not in KEYS:
                raise yaml.MarkedYAMLError(
                    problem=f"a key that is not a text: {key.value}", problem_mark=key.start_mark
                )
            if key.value in seen:
                raise yaml.MarkedYAMLError(problem=f"repeated key {key.value!r}", problem_mark=key.start_mark)
            seen.add(key.value)
        return super().construct_mapping(node, deep)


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
        # it is a SafeLoader: it builds texts, numbers, lists and objects, and nothing else
        found = yaml.load(path.read_text(encoding="utf-8"), _Strict)
        return json.dumps(found, allow_nan=False)
    except (OSError, ValueError, TypeError, yaml.YAMLError) as error:
        raise BadFile(f"{path}: {' '.join(str(error).split())}") from error
