"""Linux-only confinement for fixed, operator-owned static-analysis/build commands.

This is NOT a user-code runner and is not exposed as an agent tool. Callers must
choose the executable, arguments and allowlisted paths themselves, pass document
source over stdin, bound stdout/stderr and impose a wall-clock/process-group
timeout. Read paths are recursive when directories; write paths must be private
staging directories. Never allowlist a whole home, mounted drive or workspace.

All protections are mandatory: unavailable Landlock/seccomp means exit 126.
Landlock ABI >= 3 is required because older ABIs cannot deny truncate().
"""
from __future__ import annotations

import argparse
import ctypes
import errno
import os
import platform
import resource
import stat
import sys
from pathlib import Path


class JailError(RuntimeError):
    pass


class Ruleset(ctypes.Structure):
    _fields_ = [("handled_access_fs", ctypes.c_uint64)]


class PathRule(ctypes.Structure):
    _pack_ = 1
    _fields_ = [("allowed_access", ctypes.c_uint64), ("parent_fd", ctypes.c_int32)]


class Filter(ctypes.Structure):
    _fields_ = [("code", ctypes.c_ushort), ("jt", ctypes.c_ubyte),
                ("jf", ctypes.c_ubyte), ("k", ctypes.c_uint32)]


class Program(ctypes.Structure):
    _fields_ = [("len", ctypes.c_ushort), ("filter", ctypes.POINTER(Filter))]


EXECUTE, WRITE, READ, READ_DIR = 1, 2, 4, 8
REMOVE_DIR, REMOVE_FILE, MAKE_DIR, MAKE_REG = 16, 32, 128, 256
REFER, TRUNCATE, IOCTL_DEV = 8192, 16384, 32768
BASE_READ = ("/usr/bin", "/bin", "/lib", "/lib64", "/usr/lib",
             "/etc/ld.so.cache", "/etc/localtime", "/dev/null", "/dev/urandom")

# Native Linux UAPI numbers; a different architecture is rejected before exec.
# Deny socket creation/bind/connect (including Unix sockets), cross-process
# memory and common signal interfaces, kernel
# administration, io_uring (which can perform network operations), and metadata
# mutations Landlock does not mediate. Threads, pipes and compiler children work.
DENY_X86_64 = {
    29, 30, 31, 62, 64, 65, 66, 67, 68, 69, 70, 71, 90, 91, 92, 93, 94,
    101, 103, 126, 129, 132, 133, 134, 135, 153, 154, 155, 156, 159, 161,
    163, 164, 165, 166, 167, 168, 169, 170, 171, 172, 173, 174, 175,
    176, 179, 188, 189, 190, 197, 198, 199, 200, 206, 207, 208, 209,
    210, 212, 220, 227, 235, 236, 240, 241, 242, 243, 244, 245, 246,
    248, 249, 250, 254, 259, 260, 261, 268, 272, 279, 280, 297, 298,
    299, 300, 301, 303, 304, 305, 307, 308, 310, 311, 312, 313, 320,
    321, 323, 424, 425, 426, 427, 428, 429, 430, 431, 432, 433, 434,
    438, 440, 442, 443, 448, 452, 457, 458, 460,
} | set(range(41, 56)) | {288}
DENY_AARCH64 = {
    5, 6, 7, 14, 15, 16, 17, 18, 19, 20, 21, 26, 27, 28, 29, 30,
    33, 34, 35, 39, 40, 41, 51, 52, 53, 54, 55, 88, 89, 97, 104,
    105, 106, 107, 112, 117, 127, 129, 130, 138, 142, 149, 170, 171,
    175, 176, 180, 181, 182, 183, 184, 185, 186, 187, 188, 189,
    190, 191, 192, 193, 194, 195, 196, 217, 218, 219, 224, 225,
    235, 236, 237, 238, 239, 240, 241, 242, 243, 264, 265, 266,
    268, 269, 270, 271, 272, 273, 274, 277, 280, 282, 294,
    424, 425, 426, 427, 428, 429, 430, 431, 432, 433, 434,
    438, 440, 442, 443, 448, 452, 457, 458, 460,
} | set(range(198, 213))


def checked(result: int, operation: str) -> int:
    if result < 0:
        value = ctypes.get_errno()
        raise JailError(f"{operation}: {os.strerror(value)} (errno {value})")
    return result


def canonical(value: str, *, write: bool = False) -> Path:
    path = Path(value)
    if not path.is_absolute():
        raise JailError("allowlisted paths must be absolute")
    resolved = path.resolve(strict=True)
    # Refuse obvious broad operator mistakes. Subdirectories are still trusted
    # operator configuration; this wrapper cannot classify their contents.
    if str(resolved) in {"/", "/home", "/root", "/mnt", "/mnt/f", "/mnt/h",
                         "/tmp", "/proc", "/sys", "/dev", "/etc", "/usr"}:
        raise JailError(f"overbroad allowlisted path: {resolved}")
    info = resolved.stat()
    if not (stat.S_ISDIR(info.st_mode) or stat.S_ISREG(info.st_mode)):
        raise JailError(f"allowlisted input must be a regular file/directory: {resolved}")
    if write and not stat.S_ISDIR(info.st_mode):
        raise JailError("--write requires an existing private staging directory")
    return resolved


def landlock(libc: ctypes.CDLL, reads: list[Path], writes: list[Path]) -> None:
    abi = checked(libc.syscall(444, None, 0, 1), "Landlock ABI query")
    if abi < 3:
        raise JailError(f"Landlock ABI {abi} lacks required truncate protection (need >=3)")
    handled = (1 << 15) - 1
    if abi >= 5:
        handled |= IOCTL_DEV
    attrs = Ruleset(handled)
    rules = checked(libc.syscall(444, ctypes.byref(attrs), ctypes.sizeof(attrs), 0),
                    "Landlock create ruleset")
    try:
        def allow(path: Path, rights: int) -> None:
            fd = os.open(path, os.O_PATH | os.O_CLOEXEC)
            try:
                if not stat.S_ISDIR(os.fstat(fd).st_mode):
                    rights &= EXECUTE | READ | WRITE | TRUNCATE | IOCTL_DEV
                rule = PathRule(rights & handled, fd)
                checked(libc.syscall(445, rules, 1, ctypes.byref(rule), 0),
                        f"Landlock allow {path}")
            finally:
                os.close(fd)

        for value in BASE_READ:
            path = Path(value)
            if path.exists():
                allow(path, READ | READ_DIR | EXECUTE)
        # /proc/self resolves to the wrapper's own pid and survives exec. Do not
        # grant /proc generally or /proc/self/root/fd, which expose host paths.
        for name in ("stat", "status", "maps", "limits", "auxv", "comm"):
            path = Path(f"/proc/self/{name}")
            if path.exists():
                allow(path, READ)
        for path in reads:
            allow(path, READ | READ_DIR | EXECUTE)
        for path in writes:
            allow(path, READ | READ_DIR | EXECUTE | WRITE | REMOVE_DIR | REMOVE_FILE
                  | MAKE_DIR | MAKE_REG | REFER | TRUNCATE)
        checked(libc.prctl(38, 1, 0, 0, 0), "no_new_privs")
        checked(libc.syscall(446, rules, 0), "Landlock restrict self")
    finally:
        os.close(rules)


def seccomp(libc: ctypes.CDLL) -> None:
    machine = platform.machine().lower()
    if machine == "x86_64":
        arch, forbidden, socketpair, recvfrom = 0xC000003E, DENY_X86_64, 53, 45
    elif machine in {"aarch64", "arm64"}:
        arch, forbidden, socketpair, recvfrom = 0xC00000B7, DENY_AARCH64, 199, 207
    else:
        raise JailError(f"unsupported seccomp architecture: {machine}")
    # sock_filter: LD W ABS arch; JEQ native; KILL_PROCESS; LD syscall nr;
    # x32 syscall numbers use bit 30 and must never pass the native filter.
    rows = [(0x20, 0, 0, 4), (0x15, 1, 0, arch), (0x06, 0, 0, 0x80000000),
            (0x20, 0, 0, 0), (0x45, 0, 1, 0x40000000),
            (0x06, 0, 0, 0x80000000)]
    # Rust std::process uses an unnamed Unix socket pair for its child exec
    # error pipe. Such a pair cannot contact any other endpoint. Creation of
    # ordinary Unix/IPv4/IPv6 sockets and every bind/connect remain denied.
    rows += [(0x15, 0, 4, socketpair), (0x20, 0, 0, 16),
             (0x15, 0, 1, 1), (0x06, 0, 0, 0x7FFF0000),
             (0x06, 0, 0, 0x00050000 | errno.EPERM)]
    # recv() is implemented as recvfrom(..., NULL, NULL) on Linux. Rust uses
    # MSG_PEEK on its private exec error pair. Only that addressless form may
    # read: all preexisting socket FDs were closed/rejected, and AF_UNIX pairs
    # are the sole socket creation operation permitted by this filter.
    rows.append((0x15, 0, 10, recvfrom))
    for index, offset in enumerate((48, 52, 56, 60)):
        rows += [(0x20, 0, 0, offset), (0x15, 0, (3 - index) * 2 + 1, 0)]
    rows += [(0x06, 0, 0, 0x7FFF0000), (0x06, 0, 0, 0x00050000 | errno.EPERM)]
    for number in sorted(forbidden):
        rows += [(0x15, 0, 1, number), (0x06, 0, 0, 0x00050000 | errno.EPERM)]
    rows.append((0x06, 0, 0, 0x7FFF0000))
    array = (Filter * len(rows))(*(Filter(*row) for row in rows))
    program = Program(len(rows), array)
    checked(libc.prctl(22, 2, ctypes.byref(program), 0, 0), "seccomp install")


def bounded_int(minimum: int, maximum: int):
    def parse(value: str) -> int:
        number = int(value)
        if not minimum <= number <= maximum:
            raise argparse.ArgumentTypeError(f"must be between {minimum} and {maximum}")
        return number
    return parse


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--read", action="append", default=[])
    parser.add_argument("--write", action="append", default=[])
    parser.add_argument("--cpu", type=bounded_int(1, 600), default=10)
    parser.add_argument("--file-limit", type=bounded_int(1024, 64 * 1024 * 1024),
                        default=2 * 1024 * 1024)
    parser.add_argument("command", nargs=argparse.REMAINDER)
    args = parser.parse_args(argv)
    try:
        if sys.platform != "linux":
            raise JailError("Linux is required; no unconfined fallback")
        command = args.command
        if command[:1] == ["--"]:
            command = command[1:]
        if not command or not os.path.isabs(command[0]):
            raise JailError("an absolute fixed operator-owned executable is required after --")
        reads = [canonical(value) for value in args.read]
        writes = [canonical(value, write=True) for value in args.write]
        libc = ctypes.CDLL(None, use_errno=True)
        libc.syscall.restype = ctypes.c_long
        # No inherited capabilities via an already-open file/socket. Standard
        # streams must be ordinary files, pipes or terminals supplied by caller.
        for fd in (0, 1, 2):
            if stat.S_ISSOCK(os.fstat(fd).st_mode):
                raise JailError("socket-backed standard streams are forbidden")
        _, maximum = resource.getrlimit(resource.RLIMIT_NOFILE)
        os.closerange(3, int(maximum) if maximum != resource.RLIM_INFINITY else 1048576)
        resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
        resource.setrlimit(resource.RLIMIT_CPU, (args.cpu, args.cpu))
        resource.setrlimit(resource.RLIMIT_FSIZE, (args.file_limit, args.file_limit))
        resource.setrlimit(resource.RLIMIT_NOFILE, (256, 256))
        os.umask(0o077)
        os.chdir(writes[0] if writes else "/")
        environment = {"PATH": "/usr/bin:/bin", "HOME": "/nonexistent",
                       "LANG": "C.UTF-8", "LC_ALL": "C.UTF-8", "TZ": "UTC",
                       "OPENSSL_CONF": "/dev/null",
                       "PYTHONNOUSERSITE": "1", "PYTHONDONTWRITEBYTECODE": "1",
                       "TMPDIR": str(writes[0]) if writes else "/nonexistent"}
        landlock(libc, reads, writes)
        seccomp(libc)
        os.execve(command[0], command, environment)
    except (JailError, OSError, ValueError) as exc:
        print(f"analysis_jail: confinement/exec failed: {exc}", file=sys.stderr)
        return 126
    return 126


if __name__ == "__main__":
    raise SystemExit(main())
