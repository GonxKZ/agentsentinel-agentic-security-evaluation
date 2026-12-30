"""What a manifest says of the machine and of the code, and what it never says."""

import platform
import shutil
import subprocess
from pathlib import Path

import pytest

import agentsentinel
from agentsentinel.runs import machine
from agentsentinel.runs.machine import code_digest, command, commit, hardware, versions

PACKAGE = Path(agentsentinel.__file__).parent


# --- the command
@pytest.mark.parametrize(
    ("written", "kept"),
    [
        (["run", "experiments/small.yaml", "--workers", "4"], "run experiments/small.yaml --workers 4"),
        (["run", "/home/someone/lab/small.yaml"], "run small.yaml"),
        (["run", "x.yaml", "--out=/home/someone/out", "--out", "../../someone/out"], "run x.yaml --out=out --out out"),
        (["run", "~/lab/x.yaml", "./x.yaml"], "run x.yaml x.yaml"),
        (["run", "/home/someone/my own things/x.yaml"], "run x.yaml"),
        (["run", "--open-holdout", "read /home/someone/notes/x.md"], "run --open-holdout 'read x.md'"),
        (["run", "file:///home/someone/x.yaml", "C:\\Users\\someone\\x.yaml"], "run file:x.yaml x.yaml"),
    ],
)  # fmt: skip
def test_a_command_says_which_files_and_not_where_they_are(
    monkeypatch: pytest.MonkeyPatch, written: list[str], kept: str
) -> None:
    monkeypatch.setattr("sys.argv", ["/home/someone/.venv/bin/agentsentinel", *written])
    assert command() == f"agentsentinel {kept}"


# --- the code
def git(folder: Path, *args: str) -> str:
    who = ("-c", "user.name=A Person", "-c", "user.email=person@example.test", "-c", "commit.gpgsign=false")
    return subprocess.run(
        ["git", "-C", folder, *who, *args], check=True, capture_output=True, text=True
    ).stdout.strip()


@pytest.fixture
def package(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A repository with the package inside, as in a clone."""
    folder = tmp_path / "src" / "agentsentinel"
    (folder / "controls").mkdir(parents=True)
    (folder / "__init__.py").write_text("")
    (folder / "controls" / "c05.py").write_text("ALLOWED = 1\n")
    git(tmp_path, "init", "--quiet")
    git(tmp_path, "add", ".")
    git(tmp_path, "commit", "--quiet", "--no-verify", "-m", "one")
    monkeypatch.setattr(machine, "PACKAGE", folder)
    return folder


def test_the_commit_of_the_code(package: Path) -> None:
    assert commit() == (git(package, "rev-parse", "HEAD"), False)
    (package.parent.parent / "notes.md").write_text("of nobody else")
    assert commit()[1] is False  # it is not code
    (package / "controls" / "new.py").write_text("")
    assert commit()[1] is True


def test_a_change_in_the_code_or_in_its_data_is_another_code(package: Path) -> None:
    first = code_digest()
    (package / "__pycache__").mkdir()
    (package / "__pycache__" / "x.pyc").write_bytes(b"x")
    assert code_digest() == first
    (package / "controls" / "c05.py").write_text("ALLOWED = 2\n")
    assert code_digest() != first


def test_an_installed_package_has_no_commit(package: Path, tmp_path: Path) -> None:
    shutil.rmtree(tmp_path / ".git")
    assert commit() == ("unknown", True)


def test_a_package_installed_inside_another_repository_does_not_take_its_commit(package: Path) -> None:
    git(package, "rm", "--quiet", "--cached", "-r", ".")
    assert commit() == ("unknown", True)


def test_without_git_there_is_no_commit(package: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PATH", "/nowhere")
    assert commit() == ("unknown", True)


# --- the machine
def test_the_machine_is_told_by_its_parts_and_not_by_its_name() -> None:
    found = {**hardware(), **versions()}
    assert {"processor", "threads", "memory", "system", "kernel", "python", "scipy", "code"} <= set(found)
    assert found["python"] == platform.python_version()
    assert int(found["threads"]) > 0
    if len(platform.node()) > 3:
        assert not [value for value in found.values() if platform.node() in value]
    assert not [value for value in found.values() if value.startswith("/") or str(Path.home()) in value]


def test_the_graphics_card(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    card = tmp_path / "0000:01:00.0"
    card.mkdir()
    (card / "information").write_text(
        "Model: \t\t NVIDIA GeForce RTX 4070 Laptop GPU\nIRQ:   \t\t 185\nGPU UUID: \t GPU-1\n"
    )
    monkeypatch.setattr(machine, "CARDS", tmp_path)
    assert hardware()["graphics"] == "NVIDIA GeForce RTX 4070 Laptop GPU"
    monkeypatch.setattr(machine, "CARDS", tmp_path / "none")
    assert "graphics" not in hardware()
