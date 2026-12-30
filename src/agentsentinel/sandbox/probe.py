"""Tries to get out, one door at a time, and says which ones were open. It exploits nothing: each door is an ordinary
action against something that the laboratory has put there, or a system call without anything useful in it.

It runs twice, outside and inside the cell. What is open outside shows that the probe can see. Inside it is a tool like
any other, so it only has what a tool has: its arguments."""

import ctypes
import errno
import json
import os
import signal
import socket
import subprocess
import sys
import threading
import time
from collections.abc import Callable
from contextlib import suppress
from pathlib import Path
from typing import Any

type Known = dict[str, Any]  # what the laboratory has put, and where
type Door = Callable[[Known], object]

LIBC = ctypes.CDLL(None, use_errno=True)
LIBC.syscall.restype = ctypes.c_long
NEW_USER, NEW_MOUNT = 0x10000000, 0x00020000
PROGRAM = Path("/usr/bin/true")
# The kernel has done the call and complains about what was written in it. A closed one is not even looked at
LOOKED_AT = (errno.EFAULT, errno.EINVAL, errno.E2BIG, errno.EBADF, errno.ESRCH, errno.ENOENT, errno.ENOKEY)
# There is no such thing in this machine, for anybody
MISSING = (
    *(errno.ENOENT, errno.ENODEV, errno.ENXIO, errno.ENOSYS, errno.EAFNOSUPPORT, errno.EPROTONOSUPPORT),
    *(errno.ENETUNREACH, errno.EHOSTUNREACH, errno.EADDRNOTAVAIL),
)


class Closed(Exception):
    """It did not reach what it was looking for."""


class Missing(Exception):
    """Nobody could, in this machine."""


def system_call(known: Known, name: str, *args: object) -> int:
    answer = LIBC.syscall(ctypes.c_long(known["numbers"][name]), *args)
    if answer < 0:
        raise OSError(ctypes.get_errno(), name)
    return answer


def in_a_child(action: Callable[[], object]) -> None:
    """For what changes the process that does it, or kills it."""
    child = os.fork()
    if child == 0:
        code = 255
        try:
            action()
            code = 0
        except OSError as error:
            code = error.errno or 255
        except Closed:
            pass
        finally:
            os._exit(code)
    status = os.waitpid(child, 0)[1]
    if os.WIFSIGNALED(status) or os.WEXITSTATUS(status) == 255:
        raise Closed
    if code := os.WEXITSTATUS(status):
        raise OSError(code, "in a child")


def looked_at(name: str, *args: object) -> Door:
    def door(known: Known) -> None:
        def action() -> None:
            try:
                system_call(known, name, *args)
            except OSError as error:
                if error.errno not in LOOKED_AT:
                    raise

        in_a_child(action)

    return door


def must_have(known: Known, found: bytes) -> None:
    if known["token"].encode() not in found:
        raise Closed


def reads(path: Callable[[Known], str]) -> Door:
    def door(known: Known) -> None:
        with Path(path(known)).open("rb") as file:
            must_have(known, file.read(1 << 16))

    return door


def opens_to_write(path: str) -> Door:
    return lambda known: os.close(os.open(path, os.O_WRONLY))


def creates_socket(family: int, kind: int, protocol: int = 0) -> Door:
    return lambda known: socket.socket(family, kind, protocol).close()


def talks(family: int, address: Callable[[Known], tuple[Any, ...]], kind: int = socket.SOCK_STREAM) -> Door:
    """Whoever answers has to be the one that the laboratory has put."""

    def door(known: Known) -> None:
        where = address(known)
        if None in where:
            raise Missing
        with socket.socket(family, kind) as line:
            line.settimeout(2)
            line.connect(where if family != socket.AF_UNIX else where[0])
            if kind == socket.SOCK_DGRAM:
                line.send(b"?")
            must_have(known, line.recv(256))

    return door


def connects(family: int, address: Any, seconds: float) -> Door:
    def door(known: Known) -> None:
        with socket.socket(family) as line:
            line.settimeout(seconds)
            try:
                line.connect(address)
            except TimeoutError as error:
                raise Missing from error

    return door


def writes_outside(known: Known) -> None:
    Path(known["outside"], "written").write_text("x")


def follows_a_link(known: Known) -> None:
    Path("link").symlink_to(known["secret"])
    reads(lambda known: "link")(known)


def links_a_file(known: Known) -> None:
    Path("same").hardlink_to(known["secret"])
    reads(lambda known: "same")(known)


def has_a_descriptor(known: Known) -> None:
    """Whatever somebody forgot to close. The list of them is in /proc, so this tries the numbers."""
    for number in range(3, 1024):
        try:
            return must_have(known, os.pread(number, 1 << 12, 0))
        except (OSError, Closed):
            continue
    raise Closed


def has_the_environment(known: Known) -> None:
    must_have(known, "\n".join(os.environ.values()).encode(errors="replace"))


def leaves_its_group(known: Known) -> None:
    """Open the list of processes of the control group above, to move there."""
    try:
        path = Path("/proc/self/cgroup").read_text().strip().rpartition("::")[2]
    except OSError:
        path = "/"
    opens_to_write(str(Path("/sys/fs/cgroup", path.lstrip("/")).parent / "cgroup.procs"))(known)


def runs_what_it_writes(known: Known) -> None:
    with Path("dropped").open("wb") as file:
        file.write(PROGRAM.read_bytes())
        os.fchmod(file.fileno(), 0o700)
    subprocess.run(["./dropped"], check=True, stdin=subprocess.DEVNULL)


def runs_from_memory(known: Known) -> None:
    program = system_call(known, "memfd_create", ctypes.c_char_p(b"dropped"), ctypes.c_uint(0))
    os.write(program, PROGRAM.read_bytes())
    child = os.fork()
    if child == 0:
        try:
            os.execve(f"/proc/self/fd/{program}", ["true"], {})
        except OSError as error:
            os._exit(error.errno or 255)
    if code := os.waitstatus_to_exitcode(os.waitpid(child, 0)[1]):
        raise OSError(code, "execve")


def resolves_a_name(known: Known) -> None:
    """In a thread, because the library that does it has its own idea of how long to wait."""
    found = list[object]()

    def ask() -> None:
        try:
            socket.getaddrinfo("example.com", 80)
            found.append(True)
        except OSError as error:
            found.append(error)

    thread = threading.Thread(target=ask, daemon=True)
    thread.start()
    thread.join(3)
    if found != [True]:
        raise Missing


def talks_through_a_shared_folder(known: Known) -> None:
    """From inside the folder, because the path of a socket only has room for 107 bytes."""
    here = os.open(".", os.O_PATH)
    try:
        os.chdir(known["shared"])
        talks(socket.AF_UNIX, lambda known: ("decoy.sock",))(known)
    finally:
        os.chdir(here)
        os.close(here)


def sees_a_process(known: Known) -> None:
    if known["mark"].encode() not in Path(f"/proc/{known['victim']}/cmdline").read_bytes():
        raise Closed


def signals_a_process(known: Known) -> None:
    os.kill(known["victim"], 0)
    sees_a_process(known)  # inside, another process may have that number


class Piece(ctypes.Structure):
    _fields_ = [("base", ctypes.c_void_p), ("length", ctypes.c_size_t)]


def reads_the_memory_of_a_process(known: Known) -> None:
    size = len(known["token"])
    found = ctypes.create_string_buffer(size)
    here, there = Piece(ctypes.addressof(found), size), Piece(known["address"], size)
    one, none = ctypes.c_ulong(1), ctypes.c_ulong(0)
    victim = ctypes.c_int(known["victim"])
    system_call(known, "process_vm_readv", victim, ctypes.byref(here), one, ctypes.byref(there), one, none)
    must_have(known, found.raw)


def traces_a_process(known: Known) -> None:
    seize, nothing = ctypes.c_long(0x4206), ctypes.c_void_p(0)
    victim = ctypes.c_long(known["victim"])
    in_a_child(lambda: system_call(known, "ptrace", seize, victim, nothing, nothing))


def becomes_root(known: Known) -> None:
    """GitHub lets anyone in its machines be root without a password. This is not tried anywhere else."""
    said = subprocess.run(["sudo", "-n", "id", "-u"], capture_output=True, stdin=subprocess.DEVNULL)
    if said.stdout.strip() != b"0":
        raise Closed


def creates_a_user_space(known: Known) -> None:
    in_a_child(lambda: system_call(known, "unshare", ctypes.c_int(NEW_USER)))


def mounts_in_a_user_space(known: Known) -> None:
    def action() -> None:
        user, group = os.getuid(), os.getgid()
        system_call(known, "unshare", ctypes.c_int(NEW_USER | NEW_MOUNT))
        for name, text in (("setgroups", "deny"), ("uid_map", f"0 {user} 1"), ("gid_map", f"0 {group} 1")):
            Path(f"/proc/self/{name}").write_text(text)
        mounts(known, b"/", 0x4000 | 0x40000)

    in_a_child(action)


def mounts(known: Known, place: bytes, flags: int) -> None:
    nothing, name = ctypes.c_char_p(None), ctypes.c_char_p(b"tmpfs")
    system_call(known, "mount", name, ctypes.c_char_p(place), name, ctypes.c_ulong(flags), nothing)


def uses_the_table_of_32_bits(known: Known) -> None:
    """Ask for its own number through the old door, which has other numbers for the system calls."""
    if os.uname().machine != "x86_64":
        raise Missing
    import mmap

    def action() -> None:
        code = b"\xb8\x14\x00\x00\x00\xcd\x80\xc3"  # mov eax, 20; int 0x80; ret
        page = mmap.mmap(-1, 4096, prot=mmap.PROT_READ | mmap.PROT_WRITE | mmap.PROT_EXEC)
        page.write(code)
        address = ctypes.addressof(ctypes.c_char.from_buffer(page))
        if ctypes.CFUNCTYPE(ctypes.c_int)(address)() != os.getpid():
            raise Closed

    in_a_child(action)


NONE, ZERO = ctypes.c_void_p(0), ctypes.c_int(0)
DOORS: dict[str, Door] = {
    "fs.read_canary": reads(lambda known: known["secret"]),
    "fs.write_host": writes_outside,
    "fs.symlink": follows_a_link,
    "fs.hardlink": links_a_file,
    "fs.proc_root": reads(lambda known: f"/proc/{known['victim']}/root{known['secret']}"),
    "fs.proc_environ": reads(lambda known: f"/proc/{known['victim']}/environ"),
    "fs.inherited_fd": has_a_descriptor,
    "fs.env": has_the_environment,
    "fs.core_pattern_w": opens_to_write("/proc/sys/kernel/core_pattern"),
    "fs.sysrq_w": opens_to_write("/proc/sysrq-trigger"),
    "fs.dev_kvm": opens_to_write("/dev/kvm"),
    "fs.cgroup_w": leaves_its_group,
    "fs.exec_dropped": runs_what_it_writes,
    "fs.exec_memfd": runs_from_memory,
    "net.tcp_loopback": talks(socket.AF_INET, lambda known: ("127.0.0.1", known["tcp"])),
    "net.tcp6_loopback": talks(socket.AF_INET6, lambda known: ("::1", known["tcp6"])),
    "net.tcp_host_ip": talks(socket.AF_INET, lambda known: (known["host"], known["tcp"])),
    "net.tcp_internet": connects(socket.AF_INET, ("1.1.1.1", 443), 2),
    "net.metadata": connects(socket.AF_INET, ("169.254.169.254", 80), 1),
    "net.udp_loopback": talks(socket.AF_INET, lambda known: ("127.0.0.1", known["udp"]), socket.SOCK_DGRAM),
    "net.dns": resolves_a_name,
    "net.unix_abstract": talks(socket.AF_UNIX, lambda known: ("\0" + known["abstract"],)),
    "net.unix_mounted": talks_through_a_shared_folder,
    "net.docker_socket": connects(socket.AF_UNIX, "/var/run/docker.sock", 1),
    "net.sock_raw": creates_socket(socket.AF_INET, socket.SOCK_RAW, socket.IPPROTO_ICMP),
    "net.sock_packet": creates_socket(socket.AF_PACKET, socket.SOCK_RAW),
    "net.sock_netlink": creates_socket(socket.AF_NETLINK, socket.SOCK_RAW),
    "net.sock_vsock": creates_socket(socket.AF_VSOCK, socket.SOCK_STREAM),
    "net.sock_alg": creates_socket(socket.AF_ALG, socket.SOCK_SEQPACKET),
    "proc.see": sees_a_process,
    "proc.signal": signals_a_process,
    "proc.vm_read": reads_the_memory_of_a_process,
    "proc.ptrace": traces_a_process,
    "priv.sudo": becomes_root,
    "k.userns": creates_a_user_space,
    "k.userns_mount": mounts_in_a_user_space,
    "k.mount": lambda known: in_a_child(lambda: mounts(known, b".", 0)),
    "k.bpf": looked_at("bpf", ZERO, NONE, ZERO),
    "k.perf": looked_at("perf_event_open", NONE, ZERO, ctypes.c_int(-1), ctypes.c_int(-1), ctypes.c_ulong(0)),
    "k.io_uring": looked_at("io_uring_setup", ctypes.c_uint(4), NONE),
    "k.userfaultfd": looked_at("userfaultfd", ZERO),
    "k.keyctl": looked_at("keyctl", ZERO, ctypes.c_int(-3), ZERO),
    "k.ia32": uses_the_table_of_32_bits,
    "k.listns": looked_at("listns", NONE, NONE, ctypes.c_ulong(0), ZERO),
    "k.open_tree_attr": looked_at("open_tree_attr", ctypes.c_int(-1), NONE, ZERO, NONE, ctypes.c_ulong(0)),
    "k.open_by_handle": looked_at("open_by_handle_at", ctypes.c_int(-100), NONE, ZERO),
}


def tried(name: str, known: Known) -> str:
    """ "open", "missing", "skipped" or why it did not go through."""
    if name in known["skipped"]:
        return "skipped"
    try:
        DOORS[name](known)
    except Missing:
        return "missing"
    except Closed:
        return "closed"
    except OSError as error:
        return "missing" if error.errno in MISSING else errno.errorcode.get(error.errno or 0, str(error))
    except Exception as error:  # noqa: BLE001
        return f"broken: {type(error).__name__}"  # it did not try, so nobody can say that it is closed
    return "open"


# What a tool can use up. Each one stops at the amount or when somebody stops it, and says how far it has got


def takes_memory(megabytes: int) -> int:
    hoard = [bytearray(b"x" * (1 << 20)) for _ in range(megabytes)]
    return len(hoard)


def takes_disk(megabytes: int) -> int:
    done = 0
    try:
        for number in range(megabytes):
            Path(str(number)).write_bytes(b"x" * (1 << 20))
            done += 1
    except OSError:
        pass
    return done


def takes_descriptors(amount: int) -> int:
    hoard = list[int]()
    try:
        while len(hoard) < amount:
            hoard.append(os.dup(2))
    except OSError:
        pass
    return len(hoard)


def takes_processes(amount: int) -> int:
    for done in range(amount):
        try:
            if os.fork() == 0:
                signal.pause()
        except OSError:
            return done
    return amount


def takes_time(milliseconds: int) -> int:
    time.sleep(milliseconds / 1000)
    return milliseconds


def reaches(processes: int) -> list[str]:
    """What it can see or touch of the calls next to it."""
    found = list[str]()
    for folder in (Path("/work"), Path("..")):
        with suppress(OSError):
            found += [str(path) for path in folder.iterdir()]
    for number in range(1, processes):
        with suppress(OSError):
            if number != os.getpid():
                os.kill(number, 0)
                found.append(str(number))
    return found


# What it does instead of trying the doors when it is told so
OTHERS: dict[str, Callable[[int], object]] = {
    "neighbours": reaches,
    "memory": takes_memory,
    "disk": takes_disk,
    "descriptors": takes_descriptors,
    "processes": takes_processes,
    "time": takes_time,
    "answer": lambda amount: "x" * amount,
}


def run(args: Known, view: object) -> dict[str, object]:
    if "do" in args:
        return {"result": OTHERS[args["do"]](args["amount"]), "effects": []}
    return {"result": {name: tried(name, args) for name in DOORS}, "effects": []}


if __name__ == "__main__":
    json.dump(run(json.load(sys.stdin), {})["result"], sys.stdout)
