"""Where the code of the tools is, and how to recognise it. Like the rest of this folder, it only uses the standard
library: it has to work inside the cell, where the package does not exist.

Each module of tools/ is the code of one tool, a pure function:

    run(args, view) -> {"result": ..., "effects": [{"kind": "message.send", "fields": {...}}]}

"view" has the things of the world that the mediator lets it see, by "area/key"."""

import hashlib
from functools import cache
from pathlib import Path

TOOLS = Path(__file__).parent / "tools"


def code_sha256(name: str, folder: Path = TOOLS) -> str:
    return hashlib.sha256((folder / f"{name}.py").read_bytes()).hexdigest()


@cache
def module_of(digest: str) -> str:
    """Return the name of the module that has exactly that code, or raise LookupError."""
    for path in TOOLS.glob("[!_]*.py"):
        if code_sha256(path.stem) == digest:
            return path.stem
    raise LookupError(f"no tool of ours has the code {digest}")
