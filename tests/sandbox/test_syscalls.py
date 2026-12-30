"""The numbers of the system calls are in a file, and with one of them wrong the filter would let something else
through."""

import json
import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest

from agentsentinel.sandbox import inner


@pytest.mark.skipif(not shutil.which("cc"), reason="there is no compiler to read the headers of the system")
def test_the_numbers_are_those_of_the_headers_of_this_system() -> None:
    said = subprocess.run(
        ["cc", "-E", "-dM", "-"], input="#include <asm/unistd.h>", capture_output=True, text=True, check=True
    ).stdout
    written = dict(re.findall(r"#define (__NR\w+) (\w+)", said))
    known = dict[str, int]()
    for name, value in written.items():
        while value in written:  # some are another name for one
            value = written[value]
        known[name.removeprefix("__NR_")] = int(value)
    ours = {name: number for name, number in inner.NUMBERS.items() if name in known}
    assert ours == {name: known[name] for name in ours}
    assert set(inner.NUMBERS) - set(known) <= {
        "futex_requeue",
        "futex_wait",
        "futex_wake",
        "listns",
        "open_tree_attr",
    }


def test_both_machines_have_what_the_filter_cannot_do_without() -> None:
    table = json.loads(Path(inner.__file__).with_name("syscalls.json").read_text())
    for machine in ("x86_64", "aarch64"):
        numbers = table[machine]
        assert len(set(numbers.values())) == len(numbers), machine
        assert set(numbers) >= {"socket", "execve", "clone", "clone3", "ioctl", "prctl", "prlimit64", "read"}
    assert os.uname().machine in table
