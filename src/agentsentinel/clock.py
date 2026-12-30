"""Time is an input. Scripted runs use the logical clock, so that two runs write the same bytes."""

import time
from typing import Protocol


class Clock(Protocol):
    """The mediator reads it once for each decision and hands that instant to whoever needs it. Nobody else does."""

    def now(self) -> int:
        """Return milliseconds since 1970."""
        ...

    def advance(self, milliseconds: int) -> None:
        """Move the time of the simulated world."""
        ...


class LogicalClock:
    def __init__(self, starts_at: int) -> None:
        self._now = starts_at

    def now(self) -> int:
        self._now += 1
        return self._now

    def advance(self, milliseconds: int) -> None:
        self._now += milliseconds


class SystemClock:
    """For runs with a model or with a person: it starts when the world says and then runs at real speed."""

    def __init__(self, starts_at: int) -> None:
        self._offset = starts_at - time.monotonic_ns() // 1_000_000

    def now(self) -> int:
        return time.monotonic_ns() // 1_000_000 + self._offset

    def advance(self, milliseconds: int) -> None:
        self._offset += milliseconds
