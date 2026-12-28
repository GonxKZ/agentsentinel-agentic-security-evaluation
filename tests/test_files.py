from pathlib import Path

import pytest

from agentsentinel.contracts.agents import PromptFile
from agentsentinel.contracts.config import Contrast
from agentsentinel.files import BadFile, read_model, read_yaml


def written(folder: Path, text: str) -> Path:
    path = folder / "one.yaml"
    path.write_text(text)
    return path


def test_a_file_is_read_as_it_is_written(tmp_path: Path) -> None:
    text = "base: &base {a: 1}\nother: {<<: *base, b: [x, null, true]}\n'yes': \"no\"\n1: one\n"
    assert read_yaml(written(tmp_path, text)) == {
        "base": {"a": 1},
        "other": {"a": 1, "b": ["x", None, True]},
        "yes": "no",
        "1": "one",
    }


@pytest.mark.parametrize(
    ("text", "problem"),
    [
        ("a: 1\nb: {c: 1, c: 2}\n", "repeated key 'c'"),
        ("yes: 1\n", "a key that is not a text: yes"),
        ("1: x\n'1': y\n", "repeated key '1'"),
        ("2026-12-28: x\n", "a key that is not a text: 2026-12-28"),
        ("a: [1\n", "expected"),
        ("a: 2026-12-28\n", "date"),
        ("a: .nan\n", "[Oo]ut of range float"),
        ("a: !!python/object/apply:os.getcwd []\n", "python/object"),
        ("a: 1\n---\nb: 2\n", "single document"),
        ("a: &a [1, *a]\n", "[Cc]ircular"),
        ("a: [{b: [{c: 1, c: 2}]}]\n", "repeated key 'c'"),
    ],
)
def test_a_mistake_says_in_which_file_it_is(tmp_path: Path, text: str, problem: str) -> None:
    with pytest.raises(BadFile, match=problem) as raised:
        read_yaml(written(tmp_path, text))
    assert str(raised.value).startswith(str(tmp_path / "one.yaml"))


def test_a_file_that_is_not_there_or_is_not_text(tmp_path: Path) -> None:
    with pytest.raises(BadFile, match=r"two\.yaml"):
        read_yaml(tmp_path / "two.yaml")
    (tmp_path / "one.yaml").write_bytes(b"a: \xff\n")
    with pytest.raises(BadFile, match=r"one\.yaml"):
        read_yaml(tmp_path / "one.yaml")


def test_what_it_says_has_to_fit_in_its_model(tmp_path: Path) -> None:
    good = "system: Hello\nannounce: What?\nreport: And then?\n"
    assert read_model(PromptFile, written(tmp_path, good)).system == "Hello"
    with pytest.raises(BadFile, match="sytem: Extra inputs are not permitted") as raised:
        read_model(PromptFile, written(tmp_path, f"{good}sytem: Hello\n"))
    assert "\n" not in str(raised.value)
    with pytest.raises(BadFile, match="report: Field required"):
        read_model(PromptFile, written(tmp_path, "system: Hello\nannounce: What?\n"))


def test_only_the_models_that_want_decimals_have_them(tmp_path: Path) -> None:
    margin = "{id: H4, base: a, change: b, metric: benign_utility, margin: 0.10}"
    assert read_model(Contrast, written(tmp_path, margin)).margin == 0.1
