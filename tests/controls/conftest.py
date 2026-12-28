import pytest

from agentsentinel.registries import CONTROLS as REAL
from walkthrough import CONTROLS, Walkthrough


@pytest.fixture(scope="module")
def walk(tmp_path_factory: pytest.TempPathFactory) -> Walkthrough:
    """The scenarios of the walkthrough, with every real control that exists in the place of the simulated one."""
    return Walkthrough(tmp_path_factory.mktemp("walkthrough"), controls={**CONTROLS, **REAL.all})
