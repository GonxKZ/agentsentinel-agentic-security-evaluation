"""Where the cells of this user are, so that they can be stopped without asking whoever started them.

<runtime>/agentsentinel/<cell>/  cell.sock, "run", which is a link to the folder of the episode with its live.json, and
                                 "control", with the socket of the supervisor if the cell is in a container"""

import os
import re
import secrets
import shutil
import stat
import tempfile
import time
from collections.abc import Iterator
from contextlib import suppress
from dataclasses import dataclass
from pathlib import Path

from pydantic import ValidationError

from agentsentinel.contracts.live import LiveRun

REALM = "AGENTSENTINEL_REALM"  # letters and digits. Nobody finds or stops the cells of another realm
CGROUPS = Path("/sys/fs/cgroup")


def family() -> str:
    """The name that starts everything of ours in this machine: folder, control groups and containers."""
    realm = os.environ.get(REALM, "")
    if not re.fullmatch(r"[a-z0-9]{0,32}", realm):
        raise ValueError(f"{REALM} can only have small letters and digits")
    return f"agentsentinel{realm}"


def home() -> Path:
    """In memory, because the path of a socket cannot have more than 107 bytes and because nothing of it has to
    outlive the machine."""
    runtime = os.environ.get("XDG_RUNTIME_DIR")
    folder = Path(runtime or tempfile.gettempdir()) / (family() if runtime else f"{family()}-{os.getuid()}")
    folder.mkdir(mode=0o700, exist_ok=True)
    found = folder.lstat()
    if not stat.S_ISDIR(found.st_mode) or found.st_uid != os.getuid() or found.st_mode & 0o077:
        raise PermissionError(f"{folder} is not a folder that only you can open")
    return folder


def slice_group() -> Path:
    """The control group above those of all the cells of the host level."""
    user = os.getuid()
    return CGROUPS / f"user.slice/user-{user}.slice/user@{user}.service/{family()}.slice"


@dataclass(frozen=True, slots=True)
class Place:
    folder: Path

    @classmethod
    def new(cls, run: Path) -> "Place":
        place = cls(home() / secrets.token_hex(8))
        place.folder.mkdir(mode=0o700)
        (place.folder / "run").symlink_to(run.absolute())
        return place

    @property
    def name(self) -> str:
        return self.folder.name

    @property
    def door(self) -> Path:
        return self.folder / "cell.sock"

    @property
    def control(self) -> Path:
        """The folder of its supervisor, at the container level."""
        return self.folder / "control"

    @property
    def level(self) -> str:
        return "container" if self.control.is_symlink() or self.control.exists() else "host"

    @property
    def scope(self) -> str:
        """The name of its control group, at the host level."""
        return f"{family()}-{self.name}.scope"

    @property
    def container(self) -> str:
        """The name of its container, when it is only for this run."""
        return f"{family()}-{self.name}"

    @property
    def run(self) -> Path:
        """The folder of the episode."""
        return (self.folder / "run").readlink()

    @property
    def live(self) -> Path:
        return self.folder / "run" / "live.json"

    def publish(self, live: LiveRun) -> None:
        """All of it or nothing, because somebody may be reading."""
        half = self.live.with_name("live.json.half")
        half.write_text(live.model_dump_json())
        half.replace(self.live)

    def read(self) -> LiveRun | None:
        try:
            return LiveRun.model_validate_json(self.live.read_bytes())
        except (OSError, ValidationError):
            return None

    def remove(self) -> None:
        """Nothing fails here: when a run ends, what matters is that it has ended."""
        with suppress(OSError):
            self.live.unlink()
        shutil.rmtree(self.folder, ignore_errors=True)


def places() -> Iterator[Place]:
    for folder in sorted(home().iterdir()):
        if (folder / "run").is_symlink():
            yield Place(folder)


def kill_group(path: Path, seconds: float = 5) -> bool:
    """End every process of a control group at once, whatever it is doing, and say whether none is left."""
    try:
        (path / "cgroup.kill").write_text("1")
        deadline = time.monotonic() + seconds
        while "populated 1" in (path / "cgroup.events").read_text():
            if time.monotonic() > deadline:
                return False
            time.sleep(0.002)
    except OSError:  # systemd removes the group as soon as it is empty
        return not path.exists()
    return True
