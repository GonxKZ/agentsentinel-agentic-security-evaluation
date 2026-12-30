"""The page and the schema of the matrix are written from it, so nobody has to remember to change them."""

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).parents[2]


def test_the_page_and_the_schema_are_those_of_this_matrix() -> None:
    script = ROOT / "scripts" / "render_matrix.py"
    done = subprocess.run([sys.executable, script, "--check"], capture_output=True, text=True, check=False)
    assert (done.stderr, done.returncode) == ("", 0)
