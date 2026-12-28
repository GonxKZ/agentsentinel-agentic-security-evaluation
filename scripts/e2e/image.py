"""Builds the image and plays the demonstration in it: without network, without privileges and with a /tmp in memory as
the only place to write in."""

from _demo import check_demo, expect, run

IMAGE = "agentsentinel-e2e"
CLOSED = (
    "docker", "run", "--rm", "--network", "none", "--read-only", "--tmpfs", "/tmp", "--cap-drop", "ALL",
    "--security-opt", "no-new-privileges", "--memory", "512m", "--pids-limit", "64",
)  # fmt: skip


def main() -> None:
    run("docker", "build", "--quiet", "--tag", IMAGE, ".")
    try:
        check_demo(run(*CLOSED, IMAGE, "demo", "--json"))
        user = run(*CLOSED, "--entrypoint", "id", IMAGE, "--user").strip()
        expect(user != "0", "it runs as root")
    finally:
        run("docker", "image", "rm", "--force", IMAGE)


if __name__ == "__main__":
    main()
