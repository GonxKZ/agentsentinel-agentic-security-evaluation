"""The risk matrix, as the rest of the code reads it."""

from collections.abc import Mapping
from functools import cache
from pathlib import Path
from types import MappingProxyType

from agentsentinel.catalogue.consistency import problems
from agentsentinel.catalogue.risks import Identifiers, Matrix, Scenario
from agentsentinel.files import BadFile, read_model

FILE = Path(__file__).with_name("risk_matrix.yaml")
IDENTIFIERS = Path(__file__).with_name("identifiers.json")


def read_matrix(path: Path) -> Matrix:
    """Read a matrix and refuse it if something in it does not hold. Everything that is wrong is said at once."""
    matrix = read_model(Matrix, path)
    found = problems(matrix, read_identifiers())
    if found:
        raise BadFile(f"{path}: {'; '.join(found)}")
    return matrix


@cache
def read_identifiers() -> Identifiers:
    """The names that exist in each official list. The texts of the lists are not here: they have other licences."""
    return read_model(Identifiers, IDENTIFIERS)


@cache
def whole_matrix() -> Matrix:
    """catalogue/risk_matrix.yaml, once it is known to hold."""
    return read_matrix(FILE)


@cache
def load_matrix() -> Mapping[str, Scenario]:
    """The scenarios by their name. The matrix command plays each one with the controls it names."""
    return MappingProxyType({one.id: one for one in whole_matrix().scenarios})
