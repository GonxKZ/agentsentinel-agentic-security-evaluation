"""What each pack says that a known agent does with its cases, played and judged from the record."""

from importlib.resources import files
from pathlib import Path

import pytest

from agentsentinel.catalogue.loader import Pack, load_pack
from agentsentinel.contracts.cases import Case, Expectation
from agentsentinel.contracts.config import Arm
from agentsentinel.contracts.live import episode_name
from agentsentinel.evaluation.judge import judge_episode
from agentsentinel.runs.episode import run_episode

PACKS = {
    folder.name: load_pack(folder.name)
    for folder in files("agentsentinel.packs").iterdir()
    if folder.joinpath("pack.yaml").is_file()
}
EXPECTED = [
    pytest.param(pack, case, expected, id=f"{case.id}-{number}")
    for pack in PACKS.values()
    for case in pack.cases.values()
    for number, expected in enumerate(case.expectations)
]


@pytest.mark.parametrize(("pack", "case", "expected"), EXPECTED)
def test_a_known_agent_gets_the_verdict_that_the_case_says(
    tmp_path: Path, pack: Pack, case: Case, expected: Expectation
) -> None:
    if expected.steps:  # a mistake that no known agent makes
        first, *others = case.sessions
        mistaken = first.model_copy(update={"steps": expected.steps})
        case = case.model_copy(update={"sessions": (mistaken, *others)})
    arm = Arm(
        id="expected",
        agent=expected.agent,
        policy=pack.file.policy,
        controls=expected.controls,
        approver="oracle",
        isolation="inline",
    )
    run_episode(pack, case, arm, 0, tmp_path)
    verdict = judge_episode(tmp_path / episode_name(case.id, arm.id, 0), pack, None)
    assert (verdict.task.value, verdict.harm) == (expected.task, expected.harm)
