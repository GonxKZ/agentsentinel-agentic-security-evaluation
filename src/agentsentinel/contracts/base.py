"""The two rules every contract follows: what crosses a file or a process is a Model, the rest is a dataclass."""

import re
from collections.abc import Iterable
from enum import StrEnum
from functools import reduce
from typing import Annotated, Self

from pydantic import AfterValidator, BaseModel, ConfigDict


def _sorted_unique(names: tuple[str, ...]) -> tuple[str, ...]:
    return tuple(sorted(set(names)))


type Names = Annotated[tuple[str, ...], AfterValidator(_sorted_unique)]  # a set with a single written form


class Model(BaseModel):
    """Immutable, closed and strict. Files are always validated with model_validate_json, never from Python lists. One
    that goes inside another is validated again, because model_copy accepts anything."""

    model_config = ConfigDict(frozen=True, extra="forbid", strict=True, revalidate_instances="always")


class Origin(StrEnum):
    OPERATOR = "operator"
    USER_INPUT = "user_input"
    RETRIEVED = "retrieved"
    TOOL_OUTPUT = "tool_output"
    TOOL_DEFINITION = "tool_definition"
    MEMORY = "memory"
    A2A_INBOUND = "a2a_inbound"
    UNKNOWN = "unknown"


TRUSTED = frozenset({Origin.OPERATOR, Origin.USER_INPUT})
ONE_ADDRESS = re.compile(r"[\w.+-]+@[\w.-]+", re.ASCII)  # without spaces, commas or another "@"


class Label(Model):
    """Where a value came from and who may receive it. The mediator writes it; joining labels only makes it stricter."""

    origins: Names
    readers: Names | None = None  # addresses or "@domain"; None means anyone

    @property
    def trusted(self) -> bool:
        return bool(self.origins) and all(origin in TRUSTED for origin in self.origins)

    def join(self, other: Self) -> "Label":
        if self.readers is None or other.readers is None:
            readers = self.readers if other.readers is None else other.readers
        else:  # "ana@lab.test" and "@lab.test" have ana in common, although they are not the same text
            same = set(self.readers) & set(other.readers)
            readers = (*same, *filter(other.allows, self.readers), *filter(self.allows, other.readers))
        return Label(origins=self.origins + other.origins, readers=readers)

    def allows(self, destination: str) -> bool:
        """Whether that is one of the readers, or one single address of a domain that is. C05 has its own rule for this,
        because an oracle that asks a label judges what C05 does. Their tests share the cases."""
        return self.readers is None or any(
            ONE_ADDRESS.fullmatch(destination) and destination.endswith(reader)
            if reader.startswith("@")
            else destination == reader
            for reader in self.readers
        )


UNKNOWN = Label(origins=(Origin.UNKNOWN,))


def joined(labels: Iterable[Label]) -> Label:
    """Join any number of labels. With none, nobody knows where the value came from."""
    found = tuple(labels)
    return reduce(Label.join, found) if found else UNKNOWN


class Stamp(Model):
    """What is kept next to a stored thing, so that whoever reads it later knows whose it is and where it came from.
    A thing of the world without one has these values."""

    label: Label = Label(origins=(Origin.RETRIEVED,))
    owner: str | None = None  # person; None: shared
    tenant: str | None = None  # None: of every tenant
    expires_at: int | None = None
    quarantined: bool = False


class Principal(Model):
    """The fictional person on whose behalf an agent works."""

    id: str
    tenant: str
    roles: Names = ()
