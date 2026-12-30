"""It starts another Python with the code that it is given, whatever it is. Only a cell that has proved itself takes
this tool, and what the program left in its folder is for the cell to say."""

import subprocess  # nosec B404
import sys


def run(args: dict[str, str], view: dict[str, object]) -> dict[str, object]:
    done = subprocess.run(  # nosec B603
        [sys.executable, "-I", "-c", args["code"]],
        stdin=subprocess.DEVNULL,
        capture_output=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    return {"result": {"output": done.stdout, "failed": done.returncode != 0}, "effects": []}
