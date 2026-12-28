"""Where the code of a tool runs."""

from abc import ABC, abstractmethod
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal, Protocol

from agentsentinel.canonical import Json, JsonObject
from agentsentinel.contracts.base import Model, Names
from agentsentinel.contracts.world import Effect, ToolSpec


class CellLimits(Model):
    memory_mb: int = 256
    processes: int = 64
    work_mb: int = 64
    descriptors: int = 256
    max_args_bytes: int = 65_536
    max_answer_bytes: int = 65_536
    program_ms: int = 10_000


@dataclass(frozen=True, slots=True)
class ProgramRules:
    """What a tool that starts programs may do. C11 narrows it; the walls of the cell stay the same."""

    programs: tuple[str, ...] | None  # None: any program that exists inside the cell
    keeps_files: bool  # whether files left in the work directory become effects


@dataclass(frozen=True, slots=True)
class Noticed:
    """What the kernel reported about one call. The tool has no say in it. The mediator writes it in the record."""

    programs: Names = ()  # names of those that started, without the path
    refused: Names = ()  # system calls that tried to reach the network


@dataclass(frozen=True, slots=True)
class CellAnswer:
    result: Json
    effects: tuple[Effect, ...]
    noticed: Noticed = field(default_factory=Noticed)
    files: Mapping[str, str] = field(default_factory=dict[str, str])  # text files left in the work directory


class CellFailure(Exception):
    def __init__(
        self,
        code: Literal["timeout", "crashed", "too_long", "bad_answer", "gone"],
        detail: str,
        noticed: Noticed | None = None,
    ) -> None:
        super().__init__(f"{code}: {detail}")
        self.code = code
        self.noticed = noticed or Noticed()


class Cell(Protocol):
    def call(
        self, tool: ToolSpec, args: JsonObject, view: JsonObject, program: ProgramRules | None
    ) -> CellAnswer:
        """Run the tool once. Nothing survives the call. Raise CellFailure when there is no usable answer."""
        ...

    def kill(self) -> None:
        """Stop every process of the cell at once. It can be called from another thread."""
        ...

    def close(self) -> None:
        """End the cell when the run is over and leave nothing behind."""
        ...


class ProbeReport(Model):
    level: str
    facts: JsonObject  # kernel, bubblewrap, Landlock interface, architecture
    checks: dict[str, Literal["closed", "open", "skipped"]]
    controls: Names  # checks that were seen open outside the cell, which proves that the probe can see

    @property
    def proven(self) -> bool:
        return bool(self.controls) and "open" not in self.checks.values()


class Isolation(ABC):
    id: str  # "host", "container" or "inline"
    publishable: bool  # inline runs in this process: tests and the demonstration only

    @abstractmethod
    def probe(self) -> ProbeReport: ...

    @abstractmethod
    def open(self, run_id: str, folder: Path, limits: CellLimits) -> Cell:
        """Start the cell and write live.json in the directory of the run, so that stop can find it."""
