"""Runs the commands of the README, one after another, in a clean clone of this commit."""

import os
import re
import subprocess
from tempfile import TemporaryDirectory

from _demo import ROOT, expect

REMOTE = "https://github.com/GonxKZ/agentsentinel-agentic-security-evaluation.git"
IMAGE = "agentsentinel-readme"


def main() -> None:
    blocks = re.findall(r"^```bash\n(.*?)^```$", (ROOT / "README.md").read_text(), re.MULTILINE | re.DOTALL)
    commands = "".join(blocks)
    expect(f"git clone {REMOTE}" in commands, "the README does not say how to get the repository")
    # git goes to this commit instead of to GitHub, and the commands stay as they are written
    here = {
        "GIT_CONFIG_COUNT": "1",
        "GIT_CONFIG_KEY_0": f"url.file://{ROOT}.insteadOf",
        "GIT_CONFIG_VALUE_0": REMOTE,
    }
    with TemporaryDirectory(prefix="agentsentinel-") as place:
        try:
            subprocess.run(
                ["bash", "-euxo", "pipefail", "-c", commands],
                cwd=place,
                env={**os.environ, **here},
                check=True,
            )
        finally:
            subprocess.run(["docker", "image", "rm", "--force", IMAGE], check=False)


if __name__ == "__main__":
    main()
