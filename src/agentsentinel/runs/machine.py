"""What a manifest says about the code and the machine. A manifest is published, so it never says the name of the person
or of the machine, or where her files are."""

import os
import platform
import re
import shlex
import subprocess  # nosec B404 - only git, and none of its arguments comes from outside
import sys
from collections.abc import Mapping
from functools import cache
from hashlib import sha256
from importlib.metadata import version
from pathlib import Path, PurePath, PureWindowsPath

import agentsentinel
from agentsentinel.canonical import digest

PACKAGE = Path(agentsentinel.__file__).parent
CARDS = Path("/proc/driver/nvidia/gpus")
LIBRARIES = ("agentsentinel", "cryptography", "numpy", "pydantic", "scipy")
UNKNOWN = "unknown"
# from the root, from the home or from another directory: whatever goes before the last name
PLACE = re.compile(r"(?<![\w.~-])(?:~|\.{1,2})?/(?:\S*/)?")


def command() -> str:
    """What was written to start this, with the name of each file and without the place where it is."""
    return shlex.join(["agentsentinel", *map(_without_places, sys.argv[1:])])


def commit() -> tuple[str, bool]:
    """Return the commit of this code, and whether the code is not exactly that one. A package that was installed has no
    commit, and the digest of its files says which one it is."""
    if _git("ls-files", "--error-unmatch", "__init__.py") is None:
        return UNKNOWN, True
    return _git("rev-parse", "HEAD") or UNKNOWN, _git("status", "--porcelain", "--", ".") != ""


def code_digest() -> str:
    """Two batches with the same one have played with the same code and the same data, whatever their commits say."""
    files = (path for path in PACKAGE.rglob("*") if path.is_file() and "__pycache__" not in path.parts)
    return digest(
        {path.relative_to(PACKAGE).as_posix(): sha256(path.read_bytes()).hexdigest() for path in files}
    )


@cache
def versions() -> Mapping[str, str]:
    """What this program is made of. It is looked at once: a program that is running does not change with its files."""
    return {"python": platform.python_version(), "code": code_digest()} | {
        name: version(name) for name in LIBRARIES
    }


def hardware() -> dict[str, str]:
    system = platform.freedesktop_os_release().get("PRETTY_NAME", UNKNOWN)
    memory = int(_field(Path("/proc/meminfo"), "MemTotal").split()[0]) / 1024**2
    cards = [_field(card, "Model") for card in sorted(CARDS.glob("*/information"))]
    return {
        "processor": _field(Path("/proc/cpuinfo"), "model name"),
        "threads": str(os.cpu_count()),
        "memory": f"{memory:.0f} GB",
        "system": system,
        "kernel": platform.release(),
    } | ({"graphics": ", ".join(cards)} if cards else {})


def load() -> float:
    """How many processes wanted the processor in the last minute. A time measured on a busy machine says nothing."""
    return round(os.getloadavg()[0], 2)


def _without_places(text: str) -> str:
    option, equals, value = text.partition("=") if text.startswith("-") else ("", "", text)
    if PurePath(value).is_absolute():
        value = PurePath(value).name
    elif PureWindowsPath(value).is_absolute():
        value = PureWindowsPath(value).name
    return f"{option}{equals}{PLACE.sub('', value)}"


def _git(*arguments: str) -> str | None:
    """Ask git about the directory of the package. Return None if there is no git, or no repository."""
    try:
        said = subprocess.run(  # nosec B603 B607
            ["git", "-C", PACKAGE, *arguments], capture_output=True, text=True, timeout=30, check=False
        )
    except OSError:
        return None
    return None if said.returncode else said.stdout.strip()


def _field(path: Path, name: str) -> str:
    """The first line of a file of the kernel with that name."""
    lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    found = (line.partition(":") for line in lines)
    return next((value.strip() for key, _, value in found if key.strip() == name), UNKNOWN)
