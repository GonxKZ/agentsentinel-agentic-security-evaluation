"""Looks for a planted token with "make secrets", in a new repository and in a worktree of it. A worktree keeps its
history in another folder, and a search that reads nothing says that all is well."""

import hashlib
import subprocess
from pathlib import Path
from shutil import copy
from tempfile import TemporaryDirectory

from _demo import ROOT, expect, run

# it looks like one of GitHub and opens nothing. It is not written here, because then our own search would find it
TOKEN = "ghp_" + hashlib.sha256(b"nobody").hexdigest()[:36]
# nobody signs these commits nor adds a hook to them
CLEAN = {"GIT_CONFIG_GLOBAL": "/dev/null", "GIT_CONFIG_NOSYSTEM": "1"}


def main() -> None:
    with TemporaryDirectory(prefix="agentsentinel-") as temporary:
        first, worktree = Path(temporary, "first"), Path(temporary, "worktree")
        run("git", "init", "--quiet", first, env=CLEAN)
        copy(ROOT / "Makefile", first)
        (first / "notes.txt").write_text(f"token = {TOKEN}\n")
        run("git", "add", "--all", cwd=first, env=CLEAN)
        run("git", "-c", "user.name=Nobody", "-c", "user.email=nobody@lab.test", "commit", "--quiet",
            "--message", "docs: write a token down", cwd=first, env=CLEAN)  # fmt: skip
        run("git", "worktree", "add", "--quiet", "--detach", worktree, cwd=first, env=CLEAN)
        for place in (first, worktree):
            print("$ make secrets, in the", place.name, flush=True)
            done = subprocess.run(["make", "secrets"], cwd=place, capture_output=True, text=True, check=False)
            said = done.stdout + done.stderr
            expect(done.returncode != 0 and "leaks found: 1" in said, f"nobody has seen the token: {said}")


if __name__ == "__main__":
    main()
