from collections.abc import Callable
from dataclasses import dataclass

import typer


@dataclass(frozen=True, slots=True)
class Command:
    """Each module of cli/commands exposes COMPONENTS with one or more of these; main.py finds them."""

    id: str  # "verify"
    target: typer.Typer | Callable[..., None]
