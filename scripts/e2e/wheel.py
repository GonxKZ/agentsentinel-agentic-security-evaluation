"""Installs the package from its wheel, far from the repository, and plays the demonstration twice."""

import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory

from _demo import ROOT, check_demo, expect, run

SECONDS = 5  # whoever tries it for the first time has to see something at once


def spent() -> float:
    """Processor time of the commands that have ended. The clock would also count what other programs do."""
    now = os.times()
    return now.children_user + now.children_system


def written_in(folder: Path) -> dict[str, bytes]:
    return {str(path.relative_to(folder)): path.read_bytes() for path in folder.rglob("*") if path.is_file()}


def main() -> None:
    with TemporaryDirectory(prefix="agentsentinel-") as temporary:
        place = Path(temporary)
        venv, locked = place / "venv", place / "locked.txt"
        run("uv", "build", "--quiet", "--wheel", "--out-dir", place, ROOT)
        run("uv", "export", "--quiet", "--frozen", "--no-default-groups", "--no-emit-project", "--no-hashes",
            "--output-file", locked)  # fmt: skip
        run("uv", "venv", "--quiet", "--python", "3.12", venv)
        wheel = next(place.glob("*.whl"))
        run("uv", "pip", "install", "--quiet", "--python", venv, "--constraints", locked, wheel)
        records = list[dict[str, bytes]]()
        for name in ("one", "other"):
            before = spent()
            said = run(
                venv / "bin/agentsentinel", "demo", "--out", name, "--json",
                cwd=place, env={"XDG_STATE_HOME": str(place / "state")},
            )  # fmt: skip
            check_demo(said)
            print(f"it took {spent() - before:.1f} s")
            expect(spent() - before < SECONDS, f"it has to take less than {SECONDS} s")
            records.append(written_in(place / name))
        expect(records[0] == records[1], "two demonstrations have written different bytes")
        starts = [
            json.loads(text.splitlines()[0]) for name, text in records[0].items() if name.endswith(".jsonl")
        ]
        levels = {start["body"]["isolation"] for start in starts}
        expect(len(starts) == 6 and levels == {"inline"}, f"there are {len(starts)} records of {levels}")


if __name__ == "__main__":
    main()
