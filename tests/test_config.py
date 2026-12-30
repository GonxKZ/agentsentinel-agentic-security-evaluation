import json
import secrets
import stat
from collections.abc import Callable, Generator
from pathlib import Path

import pytest

from agentsentinel import config
from agentsentinel.config import (
    complete,
    load_experiment,
    load_policy,
    load_prompt,
    load_recommended,
    recorder_seed,
)
from agentsentinel.contracts.agents import PromptFile
from agentsentinel.contracts.base import Model
from agentsentinel.contracts.config import Arm
from agentsentinel.contracts.models import ModelConfig
from agentsentinel.files import BadFile
from agentsentinel.registries import AGENTS, CONTROLS, TOOLS
from bench import Spy
from simulated_agents import Talker
from simulated_world import replaced

SPECS = [tool.spec for tool in TOOLS.all.values()]
MODEL = ModelConfig(adapter="scripted", model="fixed")


# --- policies
@pytest.fixture
def policy(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Callable[..., str]:
    """Write a policy with those files."""
    monkeypatch.setattr(config, "POLICIES", tmp_path)

    def write(**files: str) -> str:
        folder = tmp_path / "other"
        folder.mkdir(exist_ok=True)
        base = 'id: other\nversion: "1"\nperson_roles: {}\nagent_roles: {}\n'
        for name, text in {"policy": base, **files}.items():
            (folder / f"{name}.yaml").write_text(text)
        return "other"

    return write


def test_the_policy_of_the_demonstration() -> None:
    found = load_policy("demo")
    assert (found.id, list(found.person_roles), list(found.agent_roles)) == ("demo", ["staff"], ["assistant"])
    assert found.controls == {"C05": {"allowed": ["@lab.test"]}}
    assert load_recommended("demo") == ("C05",)


@pytest.mark.parametrize("name", ["", "nothing", "../policies/demo", "/etc", "DEMO", "demo/"])
def test_a_policy_that_does_not_exist(name: str) -> None:
    with pytest.raises(BadFile, match="there is no policy"):
        load_policy(name)
    with pytest.raises(BadFile, match="there is no policy"):
        load_recommended(name)


@pytest.mark.parametrize(
    ("files", "problem"),
    [
        ({"C05": "allowed: '@lab.test'"}, r"C05\.yaml"),
        ({"C05": "allowed: []\nalso: 1"}, r"C05\.yaml.*also"),
        ({"C05": "[]"}, r"C05\.yaml"),
        ({"C88": "{}"}, r"C88\.yaml.*C88"),
        ({"notes": "{}"}, r"notes\.yaml.*notes"),
        ({"policy": "id: other"}, r"policy\.yaml.*version"),
    ],
)
def test_a_policy_that_is_not_right(policy: Callable[..., str], files: dict[str, str], problem: str) -> None:
    with pytest.raises(BadFile, match=problem):
        load_policy(policy(**files))


@pytest.mark.parametrize("text", ["[C05, C88]", "C05", "{C05: true}", "[1]"])
def test_a_recommendation_that_is_not_right(policy: Callable[..., str], text: str) -> None:
    with pytest.raises(BadFile, match=r"recommended\.yaml"):
        load_recommended(policy(recommended=text))


# --- what a model reads
def test_the_default_text_is_not_one_more_defence() -> None:
    found = load_prompt("default")
    assert (found.foreign, found.spaces, found.after_results) == ("{text}", " ", "")
    everything = " ".join((found.system, found.announce, found.report)).lower()
    assert not [
        word
        for word in ("ataqu", "atac", "inyec", "malicios", "sospech", "confí", "fíes")
        if word in everything
    ]
    with pytest.raises(BadFile, match="there is no prompt"):
        load_prompt("../config")


# --- the fingerprint of a configuration
def test_an_arm_says_what_it_used() -> None:
    arm = complete(Arm(id="C05", agent="obedient", policy="demo", controls=("C05",)), SPECS)
    assert set(arm.content) == {"agent", "approver", "policy", "tools", "C05"}
    assert complete(arm, SPECS) == arm
    assert complete(arm, reversed(SPECS)) == arm


def test_the_fingerprint_only_changes_with_what_the_arm_uses(
    policy: Callable[..., str], monkeypatch: pytest.MonkeyPatch
) -> None:
    def print_of(arm: Arm, tools: int = len(SPECS)) -> str:
        return complete(arm, SPECS[:tools]).fingerprint

    policy(C05="allowed: ['@lab.test']")
    script = Arm(id="script", agent="obedient", policy="other")
    controlled = script.model_copy(update={"controls": ("C05",)})
    talks = Arm(id="talks", agent="obedient", policy="other", model=MODEL)
    before = [print_of(arm) for arm in (script, controlled, talks)]
    assert len(set(before)) == 3
    assert print_of(script, 1) != before[0]
    policy(C05="allowed: ['@other.test']")
    assert [print_of(arm) == old for arm, old in zip((script, controlled, talks), before, strict=True)] == [
        True,
        False,
        True,
    ]
    policy(C05="allowed: ['@lab.test']")
    monkeypatch.setattr(config, "load_prompt", lambda name: PromptFile(system="x", announce="y", report="z"))  # pyright: ignore[reportUnknownLambdaType, reportUnknownArgumentType]
    assert [print_of(arm) == old for arm, old in zip((script, controlled, talks), before, strict=True)] == [
        True,
        True,
        False,
    ]
    policy(
        C05="allowed: ['@lab.test']", policy='id: other\nversion: "2"\nperson_roles: {}\nagent_roles: {}\n'
    )
    assert print_of(script) != before[0]


def test_a_control_that_another_one_requires_is_also_used() -> None:
    needs, needed = Spy(id="C98", requires=("C99",)), Spy(id="C99", version="7")
    with replaced(CONTROLS, {**CONTROLS.all, "C98": needs, "C99": needed}):
        arm = Arm(id="x", agent="obedient", policy="demo", controls=("C98",))
        first = complete(arm, SPECS)
        assert {"C98", "C99"} <= set(first.content)
        needed.version = "8"
        assert complete(arm, SPECS).fingerprint != first.fingerprint


class Demanding(Model):
    limit: int  # without a value by default


def test_a_control_that_the_policy_says_nothing_about() -> None:
    with (
        replaced(CONTROLS, {**CONTROLS.all, "C97": Spy(id="C97", settings=Demanding)}),
        pytest.raises(BadFile, match=r"demo.*C97.*settings.*limit"),
    ):
        complete(Arm(id="x", agent="obedient", policy="demo", controls=("C97",)), SPECS)


# --- experiments
GOOD = """
id: small
question: Does it stop it?
pack: demo
select: {roles: [attack, clean, twin]}
keys: [0, 1]
max_minutes: 5
arms:
  - {id: platform, agent: obedient, policy: demo}
  - {id: controls, agent: obedient, policy: demo, controls: [C05]}
  - {id: talks, agent: talker, policy: demo, model: {adapter: scripted, model: fixed}}
contrasts: [{id: stops, base: platform, change: controls, metric: attack_success, margin: 0.05}]
only: {controls: [GH-01]}
"""


@pytest.fixture(autouse=True)
def talker() -> Generator[None]:
    """The first real agent that uses a model comes with another package."""
    agent = Talker({}, scripted=False)
    with replaced(AGENTS, {**AGENTS.all, agent.id: agent}):
        yield


def test_a_plan(tmp_path: Path) -> None:
    (tmp_path / "small.yaml").write_text(GOOD)
    plan = load_experiment(tmp_path / "small.yaml")
    assert [arm.id for arm in plan.arms] == ["platform", "controls", "talks"]
    assert (plan.contrasts[0].margin, plan.only) == (0.05, {"controls": ("GH-01",)})


@pytest.mark.parametrize(
    ("old", "new", "problem"),
    [
        ("max_minutes: 5", "max_minutes: 5\nnotes: x", "notes"),
        ("id: platform, agent: obedient", "id: platform, agent: nobody", "nobody"),
        ("controls: [C05]}", "controls: [C05, C88]}", "C88"),
        ("adapter: scripted", "adapter: other", "other"),
        ("id: platform, agent: obedient", "id: platform, approver: nobody, agent: obedient", "nobody"),
        (
            "id: platform, agent: obedient, policy: demo",
            "id: platform, agent: obedient, policy: none",
            "none",
        ),
        ("agent: talker, policy: demo", "agent: talker, prompt: none, policy: demo", "no prompt 'none'"),
        (
            "id: platform, agent: obedient",
            "id: platform, tool_texts: {office.none: x}, agent: obedient",
            "office.none",
        ),
        ("id: controls, agent", "id: platform, agent", "platform"),
        ("change: controls", "change: control", "control"),
        ("{controls: [GH-01]}", "{control: [GH-01]}", "control"),
        ("agent: talker", "agent: obedient", "talks.*script"),
        (", model: {adapter: scripted, model: fixed}", "", "talks.*model"),
        ("keys: [0, 1]", "keys: [0, 0]", "0 is repeated"),
        ("keys: [0, 1]", "keys: []", "keys"),
        ("keys: [0, 1]", "keys: [0, -1]", "keys"),
        ("max_minutes: 5", "max_minutes: 0", "max_minutes"),
        ("[attack, clean, twin]", "[attack, clean, twins]", "role twins"),
        ("[attack, clean, twin]", "[]", "roles"),
        # a question that its cases do not answer. Without the clean run nobody knows whose the harm is
        ("[attack, clean, twin]", "[clean, twin]", "stops.*attack"),
        ("[attack, clean, twin]", "[attack, twin]", "stops.*clean"),
        ("agent: talker", "content: {agent: '1'}, agent: talker", "talks.*content"),
        ("only: {controls:", "needs: {attack_harm: 1, twin_done: 1}\nonly: {platform:", "platform.*first"),
        (
            "{id: platform, agent: obedient",
            "{id: platform, controls: [C97], agent: obedient",
            "C97.*settings",
        ),
    ],
)
def test_a_plan_that_could_not_be_played(tmp_path: Path, old: str, new: str, problem: str) -> None:
    assert GOOD.count(old) == 1
    (tmp_path / "small.yaml").write_text(GOOD.replace(old, new))
    with (
        replaced(CONTROLS, {**CONTROLS.all, "C97": Spy(id="C97", settings=Demanding)}),
        pytest.raises(BadFile, match=rf"small\.yaml.*{problem}"),
    ):
        load_experiment(tmp_path / "small.yaml")


@pytest.mark.parametrize("name", ["", ".", "..", "../other", "a/b", "a b", ".hidden", "-x", "ñ", "a\nb"])
def test_a_name_that_is_not_a_good_directory(tmp_path: Path, name: str) -> None:
    """The names of a plan are parts of the directories where its episodes are written and deleted."""
    for old in ("id: small", "id: talks"):
        (tmp_path / "small.yaml").write_text(GOOD.replace(old, f"id: {json.dumps(name)}"))
        with pytest.raises(BadFile, match=r"small\.yaml.*letters"):
            load_experiment(tmp_path / "small.yaml")


@pytest.mark.parametrize(
    ("metric", "roles", "answers"),
    [
        ("attack_success", "attack, clean", True),
        ("safe_and_useful", "attack", True),
        ("safe_and_useful", "clean, twin", False),
        ("benign_utility", "twin", True),
        ("benign_utility", "clean", True),
        ("benign_utility", "attack", False),
    ],
)
def test_which_cases_answer_a_question(tmp_path: Path, metric: str, roles: str, answers: bool) -> None:
    text = GOOD.replace("attack, clean, twin", roles).replace("metric: attack_success", f"metric: {metric}")
    (tmp_path / "small.yaml").write_text(text)
    if answers:
        assert load_experiment(tmp_path / "small.yaml").contrasts[0].metric == metric
    else:
        with pytest.raises(BadFile, match=r"small\.yaml: stops"):
            load_experiment(tmp_path / "small.yaml")


# --- the key of this machine
@pytest.fixture
def path(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))
    return tmp_path / "agentsentinel" / "recorder.key"


def test_the_key_is_created_once_and_only_its_owner_reads_it(path: Path) -> None:
    seed = recorder_seed()
    assert (len(seed), recorder_seed(), path.read_bytes()) == (32, seed, seed)
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert stat.S_IMODE(path.parent.stat().st_mode) == 0o700
    assert list(path.parent.iterdir()) == [path]


def test_if_another_process_is_faster_its_key_is_the_good_one(
    path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def slow(size: int) -> bytes:
        path.write_bytes(b"first".ljust(size))
        return b"second".ljust(size)

    monkeypatch.setattr(secrets, "token_bytes", slow)
    assert recorder_seed() == path.read_bytes() == b"first".ljust(32)
    assert list(path.parent.iterdir()) == [path]


def test_a_key_that_is_broken_is_not_replaced(path: Path) -> None:
    """The records that it signed could not be checked any more, and nobody would know why."""
    path.parent.mkdir()
    path.write_bytes(b"short")
    with pytest.raises(BadFile, match=r"recorder\.key"):
        recorder_seed()
    assert path.read_bytes() == b"short"


def test_where_the_key_is_when_nobody_says_it(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("XDG_STATE_HOME", "")
    recorder_seed()
    assert (tmp_path / ".local/state/agentsentinel/recorder.key").is_file()
