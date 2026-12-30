"""What a process gives up before it runs the code of a tool: limits, Landlock and seccomp. It cannot take any of it
back, and neither can what it starts.

The standard library has no functions for this, so the system calls are made by number."""

import ctypes
import errno
import fcntl
import json
import os
import resource
import struct
from collections.abc import Iterable, Mapping, Sequence
from pathlib import Path
from typing import NamedTuple

MACHINE = os.uname().machine
NUMBERS: Mapping[str, int] = json.loads(Path(__file__).with_name("syscalls.json").read_text())[MACHINE]
LIBC = ctypes.CDLL(None, use_errno=True)
LIBC.syscall.restype = ctypes.c_long

# What Landlock tells apart in a file system, in its order. Without a name: sockets, pipes and devices
EXECUTE, WRITE_FILE, READ_FILE, READ_DIR, REMOVE_DIR, REMOVE_FILE = (1 << bit for bit in range(6))
MAKE_DIR, MAKE_FILE, MAKE_LINK, MOVE, TRUNCATE = (1 << bit for bit in (7, 8, 12, 13, 14))
EVERY_FILE_RIGHT, EVERY_TCP_RIGHT, EVERY_SCOPE = (1 << 16) - 1, 0b11, 0b11
READ = READ_FILE | READ_DIR
OWN = READ | WRITE_FILE | TRUNCATE | REMOVE_DIR | REMOVE_FILE | MAKE_DIR | MAKE_FILE | MAKE_LINK | MOVE
LANDLOCK = 6  # the first version that keeps signals and abstract sockets inside

# What seccomp may answer, and the machine that its filters are written for
ALLOW, NOTIFY, KILL, FAIL = 0x7FFF0000, 0x7FC00000, 0x80000000, 0x00050000
REFUSE, ABSENT, UNSUPPORTED, PRETEND = (FAIL | code for code in (errno.EPERM, errno.ENOSYS, errno.ENOTSUP, 0))
LOAD, EQUAL, AT_LEAST, ANY_BIT, ANSWER = 0x20, 0x15, 0x35, 0x45, 0x06
ARCHITECTURE = {"x86_64": 0xC000003E, "aarch64": 0xC00000B7}
THREAD, NAMESPACES = 0x10000, 0x7E020080  # flags of clone
# TCGETS, TIOCGWINSZ, FIONREAD, FIONBIO, FIONCLEX, FIOCLEX and TCGETS2: a program asks if it writes in a terminal
IOCTLS = (0x5401, 0x5413, 0x541B, 0x5421, 0x5450, 0x5451, 0x802C542A)
SET_NAME, GET_NAME = 15, 16  # options of prctl

type Line = tuple[int, int, int, int]  # code, how many to skip if it is true and if it is false, value

# Files, memory, threads, clocks and its own signals: what a tool written in Python needs
NEEDED = """
read write readv writev pread64 pwrite64 preadv pwritev preadv2 pwritev2 open openat creat close close_range stat fstat
lstat newfstatat statx statfs fstatfs access faccessat faccessat2 lseek getdents getdents64 fcntl flock fsync fdatasync
sync_file_range ftruncate truncate fallocate fadvise64 readahead copy_file_range sendfile dup dup2 dup3 pipe pipe2
eventfd2 poll ppoll select pselect6 epoll_create1 epoll_ctl epoll_wait epoll_pwait epoll_pwait2 getcwd chdir fchdir
mkdir mkdirat rmdir unlink unlinkat rename renameat renameat2 link linkat symlink symlinkat readlink readlinkat fchmod
umask mmap munmap mprotect mremap madvise brk msync futex futex_wait futex_wake futex_waitv futex_requeue
set_robust_list get_robust_list rseq membarrier sched_yield sched_getaffinity sched_getscheduler sched_getparam getcpu
set_tid_address gettid getpid getppid getuid geteuid getgid getegid getgroups getresuid getresgid getpgid getpgrp getsid
clock_gettime clock_getres clock_nanosleep nanosleep gettimeofday time times getrusage sysinfo uname rt_sigaction
rt_sigprocmask rt_sigreturn rt_sigpending rt_sigtimedwait rt_sigsuspend sigaltstack tgkill exit exit_group wait4 waitid
getrandom getrlimit arch_prctl restart_syscall
"""
# What a shell or a compiler needs besides. Not setsid nor setpgid: the keeper ends a call by its group of processes
PROGRAMS = """
execve kill tkill fork vfork pause alarm getitimer setitimer signalfd4 timerfd_create timerfd_settime tee splice
"""
# Landlock does not look at these, and everything inside belongs to one user: a tool could close the folder where all of
# them work, or leave a message in its date. Ordinary programs only need to hear that it is done, or that there is none
BY_PATH = ("chmod", "fchmodat", "fchmodat2", "utime", "utimes", "futimesat")
ATTRIBUTES = [f"{how}{what}xattr" for what in ("get", "set", "list", "remove") for how in ("", "l", "f")]


class Notice(NamedTuple):
    """A system call that waits for an answer."""

    id: int
    pid: int
    number: int
    args: tuple[int, ...]


def system_call(name: str, *args: int | bytes | None) -> int:
    """Return what the kernel answers, or raise OSError with its reason."""
    words = [ctypes.c_long(arg) if isinstance(arg, int) else arg for arg in args]
    answer = LIBC.syscall(ctypes.c_long(NUMBERS[name]), *words)
    if answer < 0:
        raise OSError(ctypes.get_errno(), f"{name}: {os.strerror(ctypes.get_errno())}")
    return answer


def landlock_version() -> int:
    """0 if this kernel has none."""
    try:
        return system_call("landlock_create_ruleset", None, 0, 1)
    except OSError:
        return 0


def adopt_orphans() -> None:
    """What a child leaves behind when it ends becomes ours, so that we can wait for it."""
    system_call("prctl", 36, 1, 0, 0, 0)


def limit(descriptors: int, file_bytes: int) -> None:
    """Memory, processes and the size of the folder have their limit outside, for the cell as a whole."""
    for what, value in (
        (resource.RLIMIT_NOFILE, descriptors),
        (resource.RLIMIT_FSIZE, file_bytes),
        (
            resource.RLIMIT_CORE,
            1,
        ),  # with 0, the kernel would still start the crash handler of the machine, as root
    ):
        resource.setrlimit(what, (value, value))


def landlock(allowed: Mapping[Path, int]) -> None:
    """Keep only these rights, by path. TCP, signals and abstract sockets cannot reach anything outside."""
    every = struct.pack("QQQ", EVERY_FILE_RIGHT, EVERY_TCP_RIGHT, EVERY_SCOPE)
    rules = system_call("landlock_create_ruleset", every, len(every), 0)
    for path, rights in allowed.items():
        place = os.open(path, os.O_PATH | os.O_CLOEXEC)
        system_call("landlock_add_rule", rules, 1, struct.pack("=Qi", rights, place), 0)
        os.close(place)
    _no_new_privileges()
    system_call("landlock_restrict_self", rules, 0)
    os.close(rules)


def report(programs: bool) -> int:
    """From now on, whoever creates a socket or starts a program waits until somebody answers through the descriptor
    that this returns. Whoever calls this is under the same rule, and must do neither."""
    names = ("socket", "execve") if programs else ("socket",)
    return _install([*_same_table(), *_each(_numbers(names), NOTIFY), (ANSWER, 0, 0, ALLOW)], 1 << 3)


def allow_only(programs: bool) -> None:
    """Refuse everything that a tool does not need. A socket goes through here because report() stops it."""
    new_process = [
        *((ANY_BIT, 0, 1, NAMESPACES), (ANSWER, 0, 0, REFUSE)),
        *((ANY_BIT, 0, 1, THREAD), (ANSWER, 0, 0, ALLOW)),
    ]
    names = f"{NEEDED} socket {PROGRAMS if programs else ''}".split()
    lines = [
        *_same_table(),
        *_each(_numbers(["clone3"]), ABSENT),  # its flags are in memory; without it the library uses clone
        *_when("clone", 0, new_process, ALLOW if programs else REFUSE),
        *_when("ioctl", 1, _each(IOCTLS, ALLOW), REFUSE),
        # the rest of its options would let it hide its memory or add a filter that answers before ours
        *_when("prctl", 0, _each((SET_NAME, GET_NAME), ALLOW), REFUSE),
        *_when("prlimit64", 0, _each((0,), ALLOW), REFUSE),  # its own limits, not those of its keeper
        *_each(_numbers(BY_PATH), PRETEND),
        *_each(_numbers(ATTRIBUTES), UNSUPPORTED),
        *_when("utimensat", 1, [(EQUAL, 0, 3, 0), (LOAD, 0, 0, 28), *_each((0,), ALLOW)], PRETEND),
        *_each(_numbers(names), ALLOW),
        (ANSWER, 0, 0, REFUSE),
    ]
    _install(lines)


def next_notice(listener: int) -> Notice | None:
    """Return who waits for an answer, or nothing if it has died in the meantime."""
    space = bytearray(80)
    try:
        fcntl.ioctl(listener, 0xC0502100, space)
    except OSError as error:
        if error.errno == errno.ENOENT:
            return None
        raise
    found = struct.unpack("=QIIiIQ6Q", space)
    return Notice(found[0], found[1], found[3], found[6:])


def answer(listener: int, notice: Notice, error: int | None = None) -> bool:
    """Let it go on or make it fail with that error. Say whether it was still waiting."""
    reply = struct.pack("=QqiI", notice.id, 0, -(error or 0), error is None)
    try:
        fcntl.ioctl(listener, 0xC0182101, reply)
    except OSError as failed:
        if failed.errno == errno.ENOENT:
            return False
        raise
    return True


def _numbers(names: Iterable[str]) -> list[int]:
    return [NUMBERS[name] for name in names if name in NUMBERS]  # arm has no "open", only "openat"


def _same_table() -> list[Line]:
    """Nobody comes in through the table of another architecture, where the numbers mean something else."""
    lines = [(LOAD, 0, 0, 4), (EQUAL, 1, 0, ARCHITECTURE[MACHINE]), (ANSWER, 0, 0, KILL), (LOAD, 0, 0, 0)]
    if MACHINE == "x86_64":  # the calls of x32 have this bit
        lines += [(AT_LEAST, 0, 1, 1 << 30), (ANSWER, 0, 0, KILL)]
    return lines


def _each(values: Iterable[int], action: int) -> list[Line]:
    return [line for value in values for line in ((EQUAL, 0, 1, value), (ANSWER, 0, 0, action))]


def _when(name: str, argument: int, lines: Sequence[Line], otherwise: int) -> list[Line]:
    """What to answer to that system call after looking at one of its arguments."""
    inside = [(LOAD, 0, 0, 16 + 8 * argument), *lines, (ANSWER, 0, 0, otherwise)]
    return [(EQUAL, 0, len(inside), NUMBERS[name]), *inside]


def _no_new_privileges() -> None:
    system_call("prctl", 38, 1, 0, 0, 0)


class _Filter(ctypes.Structure):
    _fields_ = [("length", ctypes.c_ushort), ("lines", ctypes.c_char_p)]


def _install(lines: Sequence[Line], flags: int = 0) -> int:
    written = _Filter(len(lines), b"".join(struct.pack("HBBI", *line) for line in lines))
    _no_new_privileges()
    return system_call("seccomp", 1, flags, bytes(written))
